//! Generation-tagged one-shot timers (spec section 8).
//!
//! One engine thread owns the deadline heap. Cancellation removes the entry;
//! firing classifies exactly once against the target's current state and
//! generation (TMR-02/04). A payload whose target mailbox is full retries at
//! the completion-custody cadence until accepted, closed, or cancelled.
//!
//! Decisions:
//! - Fire first copies only the target's Arc and schedule generation, then
//!   takes the cell and table locks in that order. The critical section checks
//!   entry liveness, current drain/state/generation and actual capacity. An
//!   accepted admission moves the owned command into the mailbox and removes
//!   the timer entry before either guard is released. Full mailboxes stay
//!   pending; terminal outcomes remove the entry exactly once. Drain-started
//!   pending timers close instead of using completion-custody admission.
//! - Worker wake and dead-letter callbacks run after both guards are dropped.
//!   Removed entries are also destroyed outside the table lock, so a Python
//!   reference destructor cannot re-enter a held timer lock. No Python attach
//!   is needed for timer admission itself.
//! - Conformance-only holds bracket the atomic section, retry and worker wake.
//!   They are compiled out of ordinary builds and never hold an engine lock.

use std::cmp::Reverse;
use std::collections::{BinaryHeap, HashMap};
use std::sync::atomic::{AtomicU64, Ordering};
use std::sync::{Arc, Mutex};
use std::time::{Duration, Instant};

use mobe_core::{classify_timer_fire, CellState, FireDecision};
use pyo3::prelude::*;

use crate::cell::{lock, Cell, QueueEntry};
use crate::pump::TIMER_RETRY;

pub(crate) struct TimerEntry {
    pub cell: Arc<Cell>,
    /// Generation recorded at schedule time; the restart fence (TMR-02).
    pub generation: u64,
    pub command: Py<PyAny>,
    /// Absolute fire deadline (also kept in the lazy heap queue).
    pub deadline: Instant,
}

#[derive(Default)]
struct TimerInner {
    entries: HashMap<String, TimerEntry>,
    heap: BinaryHeap<Reverse<(Instant, String)>>,
    shutdown: bool,
}

#[cfg(feature = "conformance-handlers")]
#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum TimerHoldPoint {
    BeforeAdmission,
    AfterAdmission,
    Retry,
}

#[cfg(feature = "conformance-handlers")]
#[derive(Default)]
struct TimerTestHoldState {
    points: Vec<TimerHoldPoint>,
    index: usize,
    reached: bool,
    released: bool,
    fire_finished: bool,
}

#[cfg(feature = "conformance-handlers")]
pub(crate) struct TimerTestHold {
    state: Mutex<TimerTestHoldState>,
    cv: std::sync::Condvar,
}

#[cfg(feature = "conformance-handlers")]
impl TimerTestHold {
    pub(crate) fn arm(&self, points: &str) -> PyResult<()> {
        let points = points
            .split(',')
            .map(|point| match point {
                "before" => Ok(TimerHoldPoint::BeforeAdmission),
                "after" => Ok(TimerHoldPoint::AfterAdmission),
                "retry" => Ok(TimerHoldPoint::Retry),
                _ => Err(pyo3::exceptions::PyValueError::new_err(
                    "unknown timer hold point",
                )),
            })
            .collect::<PyResult<Vec<_>>>()?;
        let mut state = lock(&self.state);
        state.points = points;
        state.index = 0;
        state.reached = false;
        state.released = false;
        state.fire_finished = false;
        Ok(())
    }

    pub(crate) fn reached(&self) -> usize {
        let state = lock(&self.state);
        if state.reached {
            state.index
        } else {
            0
        }
    }

    pub(crate) fn fire_finished(&self) -> bool {
        lock(&self.state).fire_finished
    }

    pub(crate) fn release(&self) {
        let mut state = lock(&self.state);
        state.released = true;
        self.cv.notify_all();
    }

    pub(crate) fn clear(&self) {
        let mut state = lock(&self.state);
        state.points.clear();
        state.index = 0;
        state.reached = false;
        state.released = true;
        self.cv.notify_all();
    }

    fn hold(&self, point: TimerHoldPoint) {
        let mut state = lock(&self.state);
        if state.points.get(state.index) != Some(&point) {
            return;
        }
        state.index += 1;
        state.reached = true;
        state.released = false;
        self.cv.notify_all();
        let deadline = Instant::now() + Duration::from_secs(30);
        while !state.released {
            let now = Instant::now();
            if now >= deadline {
                break;
            }
            let (guard, timeout) = self
                .cv
                .wait_timeout(state, deadline - now)
                .expect("timer test hold lock");
            state = guard;
            if timeout.timed_out() {
                break;
            }
        }
        state.reached = false;
        state.released = false;
    }

    fn finish(&self) {
        let mut state = lock(&self.state);
        state.fire_finished = true;
        self.cv.notify_all();
    }
}

#[cfg(feature = "conformance-handlers")]
impl Default for TimerTestHold {
    fn default() -> Self {
        Self {
            state: Mutex::new(TimerTestHoldState::default()),
            cv: std::sync::Condvar::new(),
        }
    }
}

pub(crate) struct TimerTable {
    inner: Mutex<TimerInner>,
    cv: std::sync::Condvar,
    counter: AtomicU64,
    #[cfg(feature = "conformance-handlers")]
    pub(crate) test_hold: TimerTestHold,
}

impl TimerTable {
    pub(crate) fn new() -> TimerTable {
        TimerTable {
            inner: Mutex::new(TimerInner::default()),
            cv: std::sync::Condvar::new(),
            counter: AtomicU64::new(1),
            #[cfg(feature = "conformance-handlers")]
            test_hold: TimerTestHold::default(),
        }
    }

    /// Schedule one timer; the caller has validated the target synchronously
    /// (unknown/forged handle -> KeyError, pool target / negative delay ->
    /// ValueError happen in the engine method).
    pub(crate) fn schedule(&self, cell: Arc<Cell>, delay: Duration, command: Py<PyAny>) -> String {
        let id = format!(
            "timer-{:012x}",
            self.counter.fetch_add(1, Ordering::Relaxed)
        );
        let deadline = Instant::now() + delay;
        let generation = lock(&cell.inner).generation;
        {
            let mut inner = lock(&self.inner);
            inner.entries.insert(
                id.clone(),
                TimerEntry {
                    cell,
                    generation,
                    command,
                    deadline,
                },
            );
            inner.heap.push(Reverse((deadline, id.clone())));
        }
        self.cv.notify_all();
        id
    }

    /// Cancel a pending timer: true when it was still pending (TMR-03).
    /// An entry mid-retry (fired into a full mailbox) is still pending.
    pub(crate) fn cancel(&self, timer_id: &str) -> bool {
        let removed = lock(&self.inner).entries.remove(timer_id);
        let cancelled = removed.is_some();
        drop(removed);
        if cancelled {
            self.cv.notify_all();
        }
        cancelled
    }

    /// Cancel every pending timer of one cell (stop acceptance,
    /// quarantine and the stopping phase of shutdown — TMR-05). Entries whose
    /// deadline is still in the future are removed (they would never fire);
    /// entries already due stay live so their payload is classified at
    /// processing time against the live cell state instead of being lost.
    pub(crate) fn cancel_cell(&self, cell_id: &str) {
        let removed = {
            let mut inner = lock(&self.inner);
            let now = Instant::now();
            let ids = inner
                .entries
                .iter()
                .filter(|(_, entry)| entry.cell.id == cell_id && entry.deadline > now)
                .map(|(id, _)| id.clone())
                .collect::<Vec<_>>();
            ids.into_iter()
                .filter_map(|id| inner.entries.remove(&id))
                .collect::<Vec<_>>()
        };
        drop(removed);
        self.cv.notify_all();
    }

    /// Drain start cancels every timer that is still pending, including a due
    /// entry retrying a full mailbox. Already accepted mailbox entries are not
    /// timer-table entries and remain owned by the cell's drain protocol.
    pub(crate) fn cancel_cell_for_drain(&self, cell_id: &str) {
        let removed = {
            let mut inner = lock(&self.inner);
            let ids = inner
                .entries
                .iter()
                .filter(|(_, entry)| entry.cell.id == cell_id)
                .map(|(id, _)| id.clone())
                .collect::<Vec<_>>();
            ids.into_iter()
                .filter_map(|id| inner.entries.remove(&id))
                .collect::<Vec<_>>()
        };
        drop(removed);
        self.cv.notify_all();
    }

    pub(crate) fn cancel_all(&self) {
        let removed = {
            let mut inner = lock(&self.inner);
            inner
                .entries
                .drain()
                .map(|(_, entry)| entry)
                .collect::<Vec<_>>()
        };
        drop(removed);
        self.cv.notify_all();
    }

    pub(crate) fn begin_shutdown(&self) {
        lock(&self.inner).shutdown = true;
        self.cv.notify_all();
    }

    /// The timer thread body. Runs until `begin_shutdown`. Never holds an
    /// engine lock while calling into Python.
    pub(crate) fn run(self: &Arc<Self>, _engine: Arc<crate::engine::EngineInner>) {
        loop {
            let due: Vec<String> = {
                let mut inner = lock(&self.inner);
                if inner.shutdown {
                    return;
                }
                let now = Instant::now();
                let mut due = Vec::new();
                while let Some(Reverse((deadline, _id))) = inner.heap.peek() {
                    if *deadline > now {
                        break;
                    }
                    let Reverse((_, id)) = inner.heap.pop().expect("peeked entry exists");
                    due.push(id);
                }
                if due.is_empty() {
                    let wait = inner
                        .heap
                        .peek()
                        .map(|Reverse((deadline, _))| deadline.saturating_duration_since(now))
                        .unwrap_or(Duration::from_millis(200))
                        .min(Duration::from_millis(200));
                    let (guard, _timeout) =
                        self.cv.wait_timeout(inner, wait).expect("timer table lock");
                    drop(guard);
                    continue;
                }
                due
            };
            for id in due {
                self.fire(&id);
            }
        }
    }

    /// Fire-time classification and admission share one cell-to-table
    /// critical section. Retry leaves the entry pending; all terminal outcomes
    /// take ownership before their lock-free side effects.
    fn fire(self: &Arc<Self>, timer_id: &str) {
        enum Outcome {
            Accepted,
            Retry,
            Drop(TimerEntry),
            DeadLetter(&'static str, TimerEntry),
        }

        let (cell, generation) = {
            let inner = lock(&self.inner);
            let Some(entry) = inner.entries.get(timer_id) else {
                return;
            };
            (entry.cell.clone(), entry.generation)
        };
        #[cfg(feature = "conformance-handlers")]
        self.test_hold.hold(TimerHoldPoint::BeforeAdmission);
        let outcome = {
            let mut cell_inner = lock(&cell.inner);
            let mut inner = lock(&self.inner);
            if !inner.entries.contains_key(timer_id) {
                drop(inner);
                drop(cell_inner);
                #[cfg(feature = "conformance-handlers")]
                self.test_hold.finish();
                return;
            }
            let decision = match cell_inner.state {
                CellState::Running | CellState::RestartPending if cell_inner.draining => {
                    FireDecision::FenceDrop
                }
                state => classify_timer_fire(state, cell_inner.generation == generation),
            };
            match decision {
                FireDecision::FenceDrop => Outcome::Drop(
                    inner
                        .entries
                        .remove(timer_id)
                        .expect("live timer entry exists"),
                ),
                FireDecision::DeadLetter(reason) => Outcome::DeadLetter(
                    reason,
                    inner
                        .entries
                        .remove(timer_id)
                        .expect("live timer entry exists"),
                ),
                FireDecision::Admit if cell_inner.queue.len() >= cell.capacity => Outcome::Retry,
                FireDecision::Admit => {
                    let removed = inner
                        .entries
                        .remove(timer_id)
                        .expect("live timer entry exists");
                    cell_inner.queue.push_back(QueueEntry {
                        command: removed.command,
                        reply: None,
                    });
                    Outcome::Accepted
                }
            }
        };
        match outcome {
            Outcome::Accepted => {
                #[cfg(feature = "conformance-handlers")]
                self.test_hold.hold(TimerHoldPoint::AfterAdmission);
                cell.wake();
            }
            Outcome::Retry => {
                #[cfg(feature = "conformance-handlers")]
                self.test_hold.hold(TimerHoldPoint::Retry);
                self.rearm(timer_id);
            }
            Outcome::Drop(entry) => drop(entry),
            Outcome::DeadLetter(reason, entry) => {
                crate::lifecycle::deliver_dead_letters(
                    &cell.dead_letter_sink,
                    vec![QueueEntry {
                        command: entry.command,
                        reply: None,
                    }],
                    reason,
                );
            }
        }
        #[cfg(feature = "conformance-handlers")]
        self.test_hold.finish();
    }

    fn rearm(self: &Arc<Self>, timer_id: &str) {
        let mut inner = lock(&self.inner);
        if !inner.entries.contains_key(timer_id) {
            return; // cancelled while retrying
        }
        inner.heap.push(Reverse((
            Instant::now() + TIMER_RETRY,
            timer_id.to_string(),
        )));
        drop(inner);
        self.cv.notify_all();
    }
}
