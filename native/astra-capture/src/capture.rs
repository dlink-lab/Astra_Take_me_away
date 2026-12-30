use super::{
    desktop::{self, pid},
    uia, COMPOSER, DEEP, PROGRESS,
};
use serde_json::{json, Value};
use std::{
    collections::HashMap,
    io::{self, BufRead, Write},
    sync::{
        atomic::{AtomicBool, AtomicU8, Ordering},
        mpsc::{sync_channel, SyncSender},
        Mutex, OnceLock,
    },
    thread,
    time::{Duration, Instant, SystemTime, UNIX_EPOCH},
};
use windows::Win32::{
    Foundation::*,
    Graphics::Gdi::*,
    System::Com::*,
    UI::{Accessibility::*, HiDpi::*, WindowsAndMessaging::*},
};

static WAKE: OnceLock<SyncSender<()>> = OnceLock::new();
static MODE: AtomicU8 = AtomicU8::new(COMPOSER);
static REQUESTED: AtomicBool = AtomicBool::new(false);
static TARGETS: Mutex<Vec<isize>> = Mutex::new(Vec::new());
const EXIT: u8 = 128;

fn wake() {
    if let Some(tx) = WAKE.get() {
        let _ = tx.try_send(());
    }
}

#[test]
fn move_events_ignore_foreign_controls_and_coalesce() {
    let (tx, rx) = sync_channel(1);
    WAKE.set(tx).unwrap();
    *TARGETS.lock().unwrap() = vec![123];
    let send = |id: usize, object, child| unsafe {
        event(
            HWINEVENTHOOK::default(),
            EVENT_OBJECT_LOCATIONCHANGE,
            HWND(id as *mut _),
            object,
            child,
            0,
            0,
        );
    };
    send(456, 0, 0);
    send(123, -4, 0);
    send(123, 0, 1);
    assert!(rx.try_recv().is_err());
    for _ in 0..100 {
        send(123, 0, 0)
    }
    assert!(rx.try_recv().is_ok());
    assert!(rx.try_recv().is_err());
}
unsafe extern "system" fn event(
    _: HWINEVENTHOOK,
    e: u32,
    h: HWND,
    object: i32,
    child: i32,
    _: u32,
    _: u32,
) {
    if object != 0 || child != 0 {
        return;
    }
    if e == EVENT_SYSTEM_FOREGROUND
        || TARGETS
            .lock()
            .is_ok_and(|ids| ids.contains(&(h.0 as isize)))
    {
        wake()
    }
}
fn hooks() {
    // Keep WinEvent callbacks short: the MTA reader does all UIA work.
    unsafe {
        let events = [
            EVENT_SYSTEM_FOREGROUND,
            EVENT_SYSTEM_MINIMIZESTART,
            EVENT_SYSTEM_MINIMIZEEND,
            EVENT_OBJECT_LOCATIONCHANGE,
            EVENT_OBJECT_NAMECHANGE,
        ];
        let hooks = events.map(|e| {
            SetWinEventHook(
                e,
                e,
                None,
                Some(event),
                0,
                0,
                WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS,
            )
        });
        let mut msg = MSG::default();
        while GetMessageW(&mut msg, None, 0, 0).0 > 0 {
            let _ = TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        for h in hooks {
            let _ = UnhookWinEvent(h);
        }
    }
}
fn parse(line: &str) -> u8 {
    line.split_ascii_whitespace().fold(0, |mode, word| {
        mode | match word {
            "composer" => COMPOSER,
            "deep" => DEEP,
            "progress" => PROGRESS,
            _ => 0,
        }
    })
}
fn input() {
    for line in io::stdin().lock().lines().map_while(Result::ok) {
        let new = parse(&line);
        if MODE.swap(new, Ordering::SeqCst) != new || line.starts_with("now ") {
            REQUESTED.store(true, Ordering::SeqCst);
            wake()
        }
    }
    MODE.store(EXIT, Ordering::SeqCst);
    REQUESTED.store(true, Ordering::SeqCst);
    wake()
}
struct Collector {
    owner: u32,
    desktop: desktop::Desktop,
    reader: uia::Reader,
    slots: HashMap<isize, uia::Slot>,
}
fn rect(b: RECT) -> [i32; 4] {
    [b.left, b.top, b.right, b.bottom]
}
impl Collector {
    unsafe fn collect(&mut self, mode: u8) -> windows::core::Result<Value> {
        let foreground = GetForegroundWindow();
        let fg_pid = pid(foreground);
        let mut targets = self.desktop.windows()?;
        let count = targets.len();
        *TARGETS.lock().unwrap() = targets.iter().map(|(h, _, _)| h.0 as isize).collect();
        targets.retain(|(h, _, _)| !IsIconic(*h).as_bool());
        let visible = targets.len();
        self.slots
            .retain(|id, _| targets.iter().any(|(h, _, _)| h.0 as isize == *id));
        let mut frames = vec![];
        let mut failures = vec![];
        for (h, id, image) in targets {
            let mut r = RECT::default();
            if GetWindowRect(h, &mut r).is_err() || r.left >= r.right || r.top >= r.bottom {
                failures.push("uia");
                continue;
            }
            let mut monitor = MONITORINFO {
                cbSize: std::mem::size_of::<MONITORINFO>() as u32,
                ..Default::default()
            };
            if !GetMonitorInfoW(MonitorFromWindow(h, MONITOR_DEFAULTTONEAREST), &mut monitor)
                .as_bool()
            {
                failures.push("uia");
                continue;
            }
            let mut active = h == foreground || self.owner == fg_pid;
            if !active && visible == 1 {
                let top = GetAncestor(
                    WindowFromPoint(POINT {
                        x: (r.left + r.right) / 2,
                        y: (r.bottom - 56).max(r.top + 20),
                    }),
                    GA_ROOT,
                );
                active = top == h || pid(top) == self.owner;
            }
            let key = h.0 as isize;
            let mut frame = json!({"hwnd":key,"pid":id,"title":desktop::title(h),"desktop_image":image,
            "document_title":"","reply_size":null,"text":"","headers":[],"header_keys":[],"composer_controls":[],
            "lightweight":!active,"is_codex":true,"work":rect(monitor.rcWork),
            "x":r.left,"y":r.top,"width":r.right-r.left,"height":r.bottom-r.top});
            if active || visible == 1 {
                let slot = self.slots.entry(key).or_default();
                if slot.identity.0 != id || slot.identity.1 != image {
                    *slot = uia::Slot::default();
                    slot.identity = (id, image);
                }
                if let Err(e) = self.reader.read(h, r, slot, mode, &mut frame) {
                    self.slots.remove(&key);
                    failures.push(if e.code() == E_ACCESSDENIED {
                        "access_denied"
                    } else {
                        "uia"
                    });
                    continue;
                }
            }
            frames.push(frame);
        }
        Ok(
            json!({"at":SystemTime::now().duration_since(UNIX_EPOCH).unwrap_or_default().as_millis() as u64,
            "foreground_hwnd":foreground.0 as isize,"foreground_pid":fg_pid,"targets":count,"minimized":count-visible,
            "frames":frames,"failures":failures}),
        )
    }
}
// Chromium can signal a name or position change without changing the top-level
// window. Ignore such notifications until the normal UIA refresh deadline.
fn changed(frame: &Value) -> bool {
    unsafe {
        if frame["foreground_hwnd"] != GetForegroundWindow().0 as isize
            || frame["minimized"] != 0
            || frame["targets"] == 0
        {
            return true;
        }
        frame["frames"].as_array().unwrap().iter().any(|f| {
            let h = HWND(f["hwnd"].as_i64().unwrap() as *mut _);
            let mut r = RECT::default();
            !IsWindowVisible(h).as_bool()
                || IsIconic(h).as_bool()
                || GetWindowRect(h, &mut r).is_err()
                || f["x"] != r.left
                || f["y"] != r.top
                || f["width"] != r.right - r.left
                || f["height"] != r.bottom - r.top
                || f["title"] != desktop::title(h)
        })
    }
}

fn cooldown(work: Duration, idle: Duration) -> Duration {
    let min_gap = Duration::from_millis(80).saturating_sub(work);
    min_gap
        .max(work.min(Duration::from_millis(200)))
        .saturating_sub(idle)
}

#[test]
fn waiting_for_input_is_not_provider_work() {
    let ms = Duration::from_millis;
    assert_eq!(cooldown(ms(4), ms(115)), Duration::ZERO);
    assert_eq!(cooldown(ms(4), ms(0)), ms(76));
    assert_eq!(cooldown(ms(350), ms(5)), ms(195));
    assert_eq!(cooldown(ms(350), ms(250)), Duration::ZERO);
}

pub fn run() -> Result<(), Box<dyn std::error::Error>> {
    let owner: u32 = std::env::args().nth(1).ok_or("owner")?.parse()?;
    if owner == 0 {
        return Err("owner".into());
    }
    unsafe {
        SetThreadDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2);
        CoInitializeEx(None, COINIT_MULTITHREADED).ok()?;
    }
    let (tx, rx) = sync_channel(1);
    WAKE.set(tx).unwrap();
    thread::spawn(hooks);
    thread::spawn(input);
    let mut collector = Collector {
        owner,
        desktop: Default::default(),
        reader: unsafe { uia::Reader::new()? },
        slots: Default::default(),
    };
    let mut output = io::stdout().lock();
    loop {
        let mode = MODE.load(Ordering::SeqCst);
        if mode == EXIT {
            break;
        }
        let start = Instant::now();
        let frame = unsafe { collector.collect(mode)? };
        let delay = if frame["targets"] == frame["minimized"] {
            1500
        } else if mode != 0 {
            650
        } else {
            1100
        };
        serde_json::to_writer(&mut output, &frame)?;
        output.write_all(b"\n")?;
        output.flush()?;
        let work = start.elapsed();
        let idle = Instant::now();
        let deadline = idle + Duration::from_millis(delay);
        while Instant::now() < deadline
            && rx
                .recv_timeout(deadline.saturating_duration_since(Instant::now()))
                .is_ok()
        {
            thread::sleep(cooldown(work, idle.elapsed()));
            let _ = rx.try_recv();
            if REQUESTED.swap(false, Ordering::SeqCst) || changed(&frame) {
                break;
            }
        }
    }
    drop(collector);
    unsafe { CoUninitialize() };
    Ok(())
}
#[test]
fn modes_are_independent() {
    assert_eq!(parse("now basic"), 0);
    assert_eq!(parse("basic composer"), COMPOSER);
    assert_eq!(parse("now deep progress"), DEEP | PROGRESS);
}
