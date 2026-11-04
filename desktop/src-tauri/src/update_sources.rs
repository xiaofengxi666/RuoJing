//! AtomGit Release 元数据与 Tauri 更新清单是两种协议，先查找 latest.json 附件。
use std::{sync::LazyLock, time::Duration};

use serde::Deserialize;
use url::Url;

#[derive(Deserialize)]
struct Channel { release_page: String }

static CHANNEL: LazyLock<Channel> = LazyLock::new(|| {
    serde_json::from_str(include_str!("../../update-channel.json")).expect("更新渠道配置格式无效")
});

pub fn release_page() -> &'static str { &CHANNEL.release_page }

pub fn default_source() -> &'static str {
    option_env!("RUOJING_UPDATE_ENDPOINT").map(str::trim).filter(|s| !s.is_empty()).unwrap_or(release_page())
}

/// 非 AtomGit 地址继续作为标准 Tauri HTTPS 清单处理。
fn release_api(source: &Url) -> Option<Url> {
    let parts: Vec<_> = source.path().trim_matches('/').split('/').collect();
    match (source.host_str(), parts.as_slice()) {
        (Some("atomgit.com"), [owner, repo, "releases"]) if !owner.is_empty() && !repo.is_empty() => {
            Url::parse(&format!("https://api.atomgit.com/api/v5/repos/{owner}/{repo}/releases/latest")).ok()
        }
        (Some("api.atomgit.com"), ["api", "v5", "repos", _, _, "releases", "latest"]) => Some(source.clone()),
        _ => None,
    }
}

#[derive(Deserialize)]
struct AtomGitRelease { assets: Vec<Asset> }

#[derive(Deserialize)]
struct Asset { name: String, browser_download_url: String }

fn manifest_asset(release: AtomGitRelease) -> Result<Url, String> {
    let mut assets = release.assets.into_iter().filter(|asset| asset.name == "latest.json");
    let asset = assets.next().ok_or("AtomGit 最新 Release 尚未附带 latest.json 更新清单，请发布者上传后再检查，或打开发行页面手动下载")?;
    if assets.next().is_some() { return Err("AtomGit 最新 Release 包含多个 latest.json 附件，请发布者保留唯一的更新清单".into()); }
    let url = Url::parse(&asset.browser_download_url).map_err(|_| "AtomGit 更新清单附件的下载地址无效")?;
    if url.scheme() != "https" || !url.username().is_empty() || url.password().is_some() || url.fragment().is_some() {
        return Err("AtomGit 更新清单附件必须使用 HTTPS 下载地址".into());
    }
    Ok(url)
}

fn http_error(status: u16) -> String {
    match status {
        401 | 403 => format!("AtomGit 未允许匿名检查更新（HTTP {status}）。请发布者确认公开访问，或提供可公开下载的 HTTPS latest.json 地址；也可打开发行页面手动下载"),
        404 => "AtomGit 仓库或最新 Release 不可用（HTTP 404），请确认发布地址及公开可见性".into(),
        429 => "AtomGit 请求次数已达限制（HTTP 429），请稍后重试".into(),
        _ => format!("AtomGit 检查更新失败（HTTP {status}），请稍后重试"),
    }
}

pub async fn resolve(source: Url) -> Result<Url, String> {
    let Some(api) = release_api(&source) else { return Ok(source); };
    let client = reqwest::Client::builder()
        .https_only(true)
        .timeout(Duration::from_secs(30))
        .user_agent(concat!("RuoJing/", env!("CARGO_PKG_VERSION")))
        .build().map_err(|e| format!("无法初始化更新连接：{e}"))?;
    // 不随客户端分发个人令牌，仅调用公开的官方 Release API。
    let response = client.get(api).header("Accept", "application/json").send().await
        .map_err(|e| format!("连接 AtomGit 失败：{e}"))?;
    if !response.status().is_success() { return Err(http_error(response.status().as_u16())); }
    let release = response.json::<AtomGitRelease>().await.map_err(|e| format!("AtomGit Release 信息格式无效：{e}"))?;
    manifest_asset(release)
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn configured_atomgit_page_resolves_to_the_documented_api() {
        assert_eq!(release_page(), "https://atomgit.com/xiaofengxi/RuoJing/releases");
        let api = release_api(&Url::parse(release_page()).unwrap()).unwrap();
        assert_eq!(api.as_str(), "https://api.atomgit.com/api/v5/repos/xiaofengxi/RuoJing/releases/latest");
        assert_eq!(release_api(&api).unwrap(), api);
        assert!(release_api(&Url::parse("https://updates.example.com/latest.json").unwrap()).is_none());
    }

    #[test]
    fn release_adapter_selects_the_manifest_instead_of_the_source_archive() {
        // 依据官方文档结构的合成元数据，不代表线上已发布的版本。
        let release = serde_json::from_value(serde_json::json!({
            "tag_name": "v0.4.1", "assets": [
                { "name": "RuoJing.zip", "browser_download_url": "https://downloads.example.com/source.zip" },
                { "name": "latest.json", "browser_download_url": "https://downloads.example.com/latest.json" }
            ]
        })).unwrap();
        assert_eq!(manifest_asset(release).unwrap().as_str(), "https://downloads.example.com/latest.json");
        assert!(manifest_asset(AtomGitRelease { assets: vec![] }).unwrap_err().contains("尚未附带"));
    }

    #[test]
    fn unavailable_release_is_an_actionable_error() {
        assert!(http_error(403).contains("未允许匿名"));
        assert!(http_error(404).contains("不可用"));
        assert!(http_error(429).contains("稍后重试"));
    }
}
