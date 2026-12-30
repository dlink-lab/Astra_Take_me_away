use regex::Regex;
use std::{
    collections::HashMap,
    fs::File,
    io::Read,
    path::Path,
    sync::LazyLock,
    time::{Duration, Instant},
};
use windows::{
    core::{BOOL, PWSTR},
    Win32::{Foundation::*, System::Threading::*, UI::WindowsAndMessaging::*},
};

pub fn pid(h: HWND) -> u32 {
    let mut id = 0;
    unsafe {
        GetWindowThreadProcessId(h, Some(&mut id));
    }
    id
}
pub fn title(h: HWND) -> String {
    let mut buf = [0; 512];
    let n = unsafe { GetWindowTextW(h, &mut buf) };
    String::from_utf16_lossy(&buf[..n as usize])
}
fn image(id: u32) -> Option<String> {
    let handle = unsafe { OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, id) }.ok()?;
    let mut buf = vec![0; 32768];
    let mut n = buf.len() as u32;
    let result = unsafe {
        let r =
            QueryFullProcessImageNameW(handle, PROCESS_NAME_WIN32, PWSTR(buf.as_mut_ptr()), &mut n);
        let _ = CloseHandle(handle);
        r
    };
    result.ok()?;
    Some(String::from_utf16_lossy(&buf[..n as usize]))
}
fn installation(dir: &Path) -> bool {
    static ID: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r#"(?i)<Identity\b[^>]*\bName\s*=\s*"OpenAI\.Codex""#).unwrap()
    });
    if dir.join("codex-portable-launcher.txt").is_file() {
        return true;
    }
    let mut bytes = Vec::new();
    File::open(dir.join("AppxManifest.xml"))
        .and_then(|f| f.take(4096).read_to_end(&mut bytes))
        .is_ok()
        && ID.is_match(&String::from_utf8_lossy(&bytes))
}
fn matches_app(image: &str) -> bool {
    let s = image.to_ascii_lowercase();
    let path = Path::new(&s);
    if !matches!(
        path.file_name().and_then(|x| x.to_str()),
        Some("codex.exe" | "chatgpt.exe")
    ) {
        return false;
    }
    let Some(dir) = path.parent() else {
        return false;
    };
    s.contains(r"\openai.codex_")
        || s.contains(r"\openai\codex\")
        || dir.join("resources/codex.exe").is_file()
        || installation(dir)
        || (dir.ends_with("app") && dir.parent().is_some_and(installation))
}
unsafe extern "system" fn candidate(h: HWND, arg: LPARAM) -> BOOL {
    let mut class = [0; 64];
    if IsWindowVisible(h).as_bool() {
        let n = GetClassNameW(h, &mut class);
        if class[..n as usize]
            .iter()
            .copied()
            .eq("Chrome_WidgetWin_1".encode_utf16())
        {
            // EnumWindows calls synchronously, and the Vec lives until it returns.
            (*(arg.0 as *mut Vec<HWND>)).push(h);
        }
    }
    BOOL(1)
}
#[derive(Default)]
pub struct Desktop {
    paths: HashMap<String, (Instant, bool)>,
}
impl Desktop {
    pub fn windows(&mut self) -> windows::core::Result<Vec<(HWND, u32, String)>> {
        let mut candidates: Vec<HWND> = vec![];
        unsafe {
            EnumWindows(
                Some(candidate),
                LPARAM((&mut candidates as *mut Vec<HWND>) as isize),
            )?
        };
        // Never trust a PID across enumerations. Cache disk-based identity by path.
        let mut images = HashMap::new();
        let now = Instant::now();
        self.paths.retain(|_, (expiry, _)| *expiry > now);
        Ok(candidates
            .into_iter()
            .filter_map(|h| {
                let id = pid(h);
                let path = images.entry(id).or_insert_with(|| image(id)).as_ref()?;
                let (_, valid) = self.paths.entry(path.clone()).or_insert_with(|| {
                    let ok = matches_app(path);
                    (now + Duration::from_secs(if ok { 60 } else { 5 }), ok)
                });
                valid.then(|| (h, id, path.clone()))
            })
            .collect())
    }
}
#[test]
fn rejects_lookalikes() {
    assert!(!matches_app(r"C:\Programs\Codex\Codex.exe"));
    assert!(!matches_app(r"C:\OpenAI.Codex_fake\app\Chrome.exe"));
    assert!(matches_app(r"C:\WindowsApps\OpenAI.Codex_1\app\Codex.exe"));
    assert!(matches_app(r"C:\OpenAI\Codex\ChatGPT.exe"));
}
