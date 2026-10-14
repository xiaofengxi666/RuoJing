//! 哪些地址可以拿到创作凭据、调用桌面命令（原 connection-policy.js）。
use url::Url;

/// 本机 HTTP 源（核心服务或 Vite 开发服务器），返回规范化的 origin。
pub fn local_url(value: &str) -> Result<String, String> {
    const ERR: &str = "若境核心和开发界面必须使用本机 HTTP 地址";
    let url = Url::parse(value).map_err(|_| ERR.to_string())?;
    let host_ok = matches!(url.host_str(), Some("127.0.0.1" | "localhost" | "[::1]"));
    if !matches!(url.scheme(), "http" | "https")
        || !host_ok
        || !url.username().is_empty()
        || url.password().is_some()
        || !matches!(url.path(), "" | "/")
        || url.query().is_some()
        || url.fragment().is_some()
    {
        return Err(ERR.into());
    }
    Ok(url.origin().ascii_serialization())
}

/// 只有应用文档本身（来源之一的 `/` 或 `/index.html`）可以拿到凭据。
pub fn is_app_url(value: &Url, sources: &[String]) -> bool {
    value.username().is_empty()
        && value.password().is_none()
        && matches!(value.path(), "/" | "/index.html")
        && sources.iter().any(|source| {
            Url::parse(source).is_ok_and(|s| s.origin() == value.origin())
        })
}

#[cfg(test)]
mod tests {
    use super::*;

    fn app(url: &str, sources: &[String]) -> bool {
        Url::parse(url).is_ok_and(|u| is_app_url(&u, sources))
    }

    #[test]
    fn only_the_exact_application_documents_may_acquire_the_credential() {
        let sources = vec!["http://127.0.0.1:8765".to_string(), "http://localhost:5173".to_string()];
        for url in ["http://127.0.0.1:8765/", "http://localhost:5173/index.html"] {
            assert!(app(url, &sources), "{url}");
        }
        for url in [
            "http://127.0.0.1:8765/play/p/index.html",
            "http://127.0.0.1:8765/files/p/game.html",
            "http://127.0.0.1:8766/",
            "https://foreign.example/",
            "http://user@127.0.0.1:8765/",
            "data:text/html,test",
            "http://tauri.localhost/",
        ] {
            assert!(!app(url, &sources), "{url}");
        }
    }

    #[test]
    fn startup_cannot_deliver_a_credential_to_a_remote_or_ambiguous_url() {
        assert_eq!(local_url("http://localhost:5173/").unwrap(), "http://localhost:5173");
        for url in [
            "https://remote.example",
            "file:///test",
            "http://user:pass@127.0.0.1",
            "http://127.0.0.1/play/p",
            "http://localhost?token=x",
            "http://127.0.0.1.evil.example",
        ] {
            assert!(local_url(url).is_err(), "{url}");
        }
    }
}
