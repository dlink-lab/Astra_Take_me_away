//! All COM references are created, used and dropped on the collector MTA.
use regex::Regex;
use serde_json::{json, Value};
use std::{
    sync::LazyLock,
    time::{Duration, Instant},
};
use windows::{
    core::Result,
    Win32::{
        Foundation::*,
        System::{Com::*, Ole::*, Variant::*},
        UI::Accessibility::*,
    },
};
type Element = IUIAutomationElement;
type Condition = IUIAutomationCondition;
// Liveness, title, bounds and the entire occupied row are checked every time.
// This is only a backstop for a provider that keeps detached elements alive.
const MAX_ELEMENT_AGE: Duration = Duration::from_secs(60);
const PERMISSIONS: [&str; 8] = [
    "更改权限",
    "更改權限",
    "变更权限",
    "完全访问",
    "Change permissions",
    "Change permission mode",
    "Full access",
    "Default permissions",
];
static MODEL: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)^(?:(?:GPT|Codex)[ -]?\d|o\d(?:[- ]|$)|(?:select|change|choose) model\b|(?:选择|切换|更改|選擇|切換)模型)").unwrap()
});
static SPEAKER: LazyLock<Regex> = LazyLock::new(|| {
    Regex::new(r"(?i)^(?:ChatGPT|Codex|Assistant)\s*(?:说|說|said|says)?\s*[:：]$").unwrap()
});

#[derive(Default)]
pub struct Slot {
    pub identity: (u32, String),
    doc: Option<(Instant, Element)>,
    group: Option<(Instant, Element)>,
    last_search: Option<Instant>,
    title: String,
    transcript: Option<(Instant, Element)>,
}
pub struct Reader {
    api: IUIAutomation,
    document: Condition,
    permission: Condition,
    row: Condition,
    text: Condition,
    transcript: Condition,
    common: IUIAutomationCacheRequest,
    words: IUIAutomationCacheRequest,
}
unsafe fn runtime_id(node: &Element) -> Result<Vec<i32>> {
    // The VARIANT owns the SAFEARRAY. Copy only a bounded, one-dimensional VT_I4 array.
    let value = node.GetCachedPropertyValue(UIA_RuntimeIdPropertyId)?;
    let data = &*value.Anonymous.Anonymous;
    if data.vt.0 != VT_ARRAY.0 | VT_I4.0 {
        return Ok(vec![]);
    }
    let array = data.Anonymous.parray;
    if array.is_null() || SafeArrayGetDim(array) != 1 {
        return Ok(vec![]);
    }
    let first = SafeArrayGetLBound(array, 1)?;
    let last = SafeArrayGetUBound(array, 1)?;
    if last.saturating_sub(first) >= 128 {
        return Ok(vec![]);
    }
    (first..=last)
        .map(|i| {
            let mut v = 0i32;
            SafeArrayGetElement(array, &i, (&mut v as *mut i32).cast())?;
            Ok(v)
        })
        .collect()
}
fn role(button: bool, name: &str) -> &'static str {
    if button && PERMISSIONS.iter().any(|x| name.eq_ignore_ascii_case(x)) {
        "permission"
    } else if button && MODEL.is_match(name) {
        "model"
    } else {
        "occupied"
    }
}
fn valid_doc(b: RECT, r: RECT) -> bool {
    (b.right - b.left) as f64 >= (r.right - r.left) as f64 * 0.8
        && (b.bottom - b.top) as f64 >= (r.bottom - r.top) as f64 * 0.75
}
impl Reader {
    pub unsafe fn new() -> Result<Self> {
        let api: IUIAutomation = CoCreateInstance(&CUIAutomation8, None, CLSCTX_INPROC_SERVER)?;
        let kind = |k: UIA_CONTROLTYPE_ID| {
            api.CreatePropertyCondition(UIA_ControlTypePropertyId, &VARIANT::from(k.0))
        };
        let named = |k, names: &[&str], flags| -> Result<Condition> {
            let name = |n: &str| {
                api.CreatePropertyConditionEx(UIA_NamePropertyId, &VARIANT::from(n), flags)
            };
            let mut c = name(names[0])?;
            for n in &names[1..] {
                c = api.CreateOrCondition(&c, &name(n)?)?
            }
            api.CreateAndCondition(&kind(k)?, &c)
        };
        let document = api.CreateAndCondition(
            &kind(UIA_DocumentControlTypeId)?,
            &api.CreatePropertyCondition(
                UIA_AutomationIdPropertyId,
                &VARIANT::from("RootWebArea"),
            )?,
        )?;
        let permission = named(
            UIA_ButtonControlTypeId,
            &PERMISSIONS,
            PropertyConditionFlags_IgnoreCase,
        )?;
        let transcript = named(
            UIA_GroupControlTypeId,
            &["对话", "對話", "Conversation", "Chat"],
            PropertyConditionFlags_None,
        )?;
        let text = kind(UIA_TextControlTypeId)?;
        let mut row = text.clone();
        for k in [
            UIA_ButtonControlTypeId,
            UIA_ComboBoxControlTypeId,
            UIA_CheckBoxControlTypeId,
            UIA_HyperlinkControlTypeId,
            UIA_EditControlTypeId,
            UIA_RadioButtonControlTypeId,
            UIA_SplitButtonControlTypeId,
            UIA_MenuItemControlTypeId,
            UIA_ImageControlTypeId,
            UIA_ProgressBarControlTypeId,
            UIA_SliderControlTypeId,
        ] {
            row = api.CreateOrCondition(&row, &kind(k)?)?;
        }
        let common = api.CreateCacheRequest()?;
        for p in [
            UIA_NamePropertyId,
            UIA_BoundingRectanglePropertyId,
            UIA_IsOffscreenPropertyId,
            UIA_ControlTypePropertyId,
        ] {
            common.AddProperty(p)?
        }
        let words = common.Clone()?;
        words.SetAutomationElementMode(AutomationElementMode_None)?;
        words.AddProperty(UIA_RuntimeIdPropertyId)?;
        words.AddProperty(UIA_ClassNamePropertyId)?;
        Ok(Self {
            api,
            document,
            permission,
            row,
            text,
            transcript,
            common,
            words,
        })
    }
    unsafe fn document(&self, h: HWND, r: RECT, s: &mut Slot) -> Result<(Element, String)> {
        if let Some((time, doc)) = &s.doc {
            if time.elapsed() < MAX_ELEMENT_AGE {
                if let Ok(cur) = doc.BuildUpdatedCache(&self.common) {
                    if cur.CachedIsOffscreen().is_ok_and(|x| !x.as_bool())
                        && cur.CachedBoundingRectangle().is_ok_and(|b| valid_doc(b, r))
                    {
                        return Ok((doc.clone(), cur.CachedName()?.to_string()));
                    }
                }
            }
        }
        s.doc = None;
        s.group = None;
        s.transcript = None;
        s.last_search = None;
        let root = self.api.ElementFromHandle(h)?;
        if let Ok(doc) =
            root.FindFirstBuildCache(TreeScope_Descendants, &self.document, &self.common)
        {
            if !doc.CachedIsOffscreen()?.as_bool() && valid_doc(doc.CachedBoundingRectangle()?, r) {
                let title = doc.CachedName()?.to_string();
                s.doc = Some((Instant::now(), doc.clone()));
                return Ok((doc, title));
            }
        }
        Ok((root, String::new()))
    }
    unsafe fn controls(&self, group: &Element) -> Result<Vec<Value>> {
        // A fresh row also covers transient buttons appearing between the two anchors.
        let nodes = group.FindAllBuildCache(TreeScope_Descendants, &self.row, &self.common)?;
        let mut rows = vec![];
        for i in 0..nodes.Length()? {
            let el = nodes.GetElement(i)?;
            let b = el.CachedBoundingRectangle()?;
            if el.CachedIsOffscreen()?.as_bool() || b.left >= b.right || b.top >= b.bottom {
                continue;
            }
            let k = el.CachedControlType()?;
            rows.push((
                role(
                    k == UIA_ButtonControlTypeId || k == UIA_ComboBoxControlTypeId,
                    &el.CachedName()?.to_string(),
                ),
                b,
            ));
        }
        let Some((_, anchor)) = rows
            .iter()
            .filter(|(kind, _)| *kind == "permission")
            .max_by_key(|(_, b)| b.bottom)
        else {
            return Ok(vec![]);
        };
        Ok(rows
            .iter()
            .filter(|(_, b)| b.bottom > anchor.top && b.top < anchor.bottom)
            .map(|(kind, b)| json!({"role":kind,"bounds":[b.left,b.top,b.right,b.bottom]}))
            .collect())
    }
    unsafe fn composer(&self, scope: &Element, s: &mut Slot) -> Result<Vec<Value>> {
        if let Some((time, g)) = &s.group {
            if time.elapsed() < MAX_ELEMENT_AGE {
                if let Ok(items) = self.controls(g) {
                    if !items.is_empty() {
                        return Ok(items);
                    }
                }
            }
        }
        s.group = None;
        if s.last_search
            .is_some_and(|t| t.elapsed() < Duration::from_millis(500))
        {
            return Ok(vec![]);
        }
        s.last_search = Some(Instant::now());
        let nodes =
            scope.FindAllBuildCache(TreeScope_Descendants, &self.permission, &self.common)?;
        let mut best = None;
        let mut bottom = i32::MIN;
        for i in 0..nodes.Length()? {
            let node = nodes.GetElement(i)?;
            let b = node.CachedBoundingRectangle()?;
            if !node.CachedIsOffscreen()?.as_bool() && b.top < b.bottom && b.bottom > bottom {
                best = Some(node);
                bottom = b.bottom
            }
        }
        let Some(anchor) = best else {
            return Ok(vec![]);
        };
        let group = self.api.ControlViewWalker()?.GetParentElement(&anchor)?;
        let items = self.controls(&group)?;
        s.group = Some((Instant::now(), group));
        Ok(items)
    }
    unsafe fn progress(&self, scope: &Element, s: &mut Slot) -> Result<Option<[i64; 2]>> {
        if !s
            .transcript
            .as_ref()
            .is_some_and(|(t, _)| t.elapsed() < MAX_ELEMENT_AGE)
        {
            let Ok(group) = scope.FindFirst(TreeScope_Descendants, &self.transcript) else {
                return Ok(None);
            };
            if !group
                .CurrentClassName()?
                .to_string()
                .contains("thread-scroll-container")
            {
                return Ok(None);
            }
            s.transcript = Some((Instant::now(), group));
        }
        let Some((_, group)) = &s.transcript else {
            return Ok(None);
        };
        let nodes = group.FindAllBuildCache(TreeScope_Children, &self.text, &self.words)?;
        let (mut marker, mut length, mut visible) = (0, 0i64, false);
        for i in 0..nodes.Length()? {
            let el = nodes.GetElement(i)?;
            let name = el.CachedName()?;
            if el.CachedClassName()?.to_string().starts_with("sr-only") {
                let text = name.to_string();
                if matches!(
                    text.as_str(),
                    "最新一条回复" | "最新一條回覆" | "Latest reply"
                ) {
                    break;
                }
                marker = if SPEAKER.is_match(&text) {
                    runtime_id(&el)?.last().copied().unwrap_or(0)
                } else {
                    0
                };
                length = 0;
                visible = false;
            } else if marker != 0 && !name.is_empty() {
                length += name.len() as i64;
                visible = !el.CachedIsOffscreen()?.as_bool();
            }
        }
        Ok((visible && length > 0).then_some([marker as i64, length]))
    }
    unsafe fn content(&self, scope: &Element, r: RECT, frame: &mut Value) -> Result<()> {
        let nodes = scope.FindAllBuildCache(TreeScope_Descendants, &self.text, &self.words)?;
        let mut names = vec![];
        let mut headers = vec![];
        let mut keys = vec![];
        for i in 0..nodes.Length()?.min(2500) {
            let el = nodes.GetElement(i)?;
            if el.CachedIsOffscreen()?.as_bool() {
                continue;
            }
            let name = el.CachedName()?.to_string();
            if name.is_empty() {
                continue;
            }
            let b = el.CachedBoundingRectangle()?;
            let x = (b.left - r.left) as f64 / (r.right - r.left) as f64;
            if (0.16..0.84).contains(&x) && b.top < r.top + 145 {
                headers.push(name.clone());
                keys.push(
                    runtime_id(&el)?
                        .iter()
                        .map(i32::to_string)
                        .collect::<Vec<_>>()
                        .join("."),
                );
            }
            names.push(name);
        }
        let units: Vec<u16> = names.join("\n").encode_utf16().collect();
        frame["text"] = Value::String(String::from_utf16_lossy(
            &units[units.len().saturating_sub(200000)..],
        ));
        frame["headers"] = json!(headers);
        frame["header_keys"] = json!(keys);
        Ok(())
    }
    pub unsafe fn read(
        &self,
        h: HWND,
        r: RECT,
        s: &mut Slot,
        mode: u8,
        frame: &mut Value,
    ) -> Result<()> {
        let (scope, title) = self.document(h, r, s)?;
        if s.title != title {
            s.group = None;
            s.transcript = None;
            s.last_search = None;
            s.title = title.clone()
        }
        frame["document_title"] = json!(title);
        if frame["lightweight"] == true {
            return Ok(());
        }
        if mode & super::DEEP != 0
            || matches!(
                title.trim().to_ascii_lowercase().as_str(),
                "" | "codex" | "chatgpt"
            )
        {
            self.content(&scope, r, frame)?;
        }
        if mode & super::COMPOSER != 0 {
            frame["composer_controls"] = json!(self.composer(&scope, s)?)
        }
        if mode & super::PROGRESS != 0 {
            frame["reply_size"] = json!(self.progress(&scope, s)?);
        }
        Ok(())
    }
}
#[test]
fn anchors_do_not_hide_occupied_space() {
    assert_eq!(role(true, "完全访问"), "permission");
    assert_eq!(role(true, "Change Permissions"), "permission");
    assert_eq!(role(true, "GPT-6.3 Astra 高"), "model");
    assert_eq!(role(true, "切换模型"), "model");
    assert_eq!(role(false, "GPT-6.3"), "occupied");
    assert_eq!(role(true, "Send"), "occupied");
}
