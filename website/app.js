// Shows only the latest approved stable release. GitHub's "latest release" endpoint never returns drafts or
// prereleases (such as the update-test build). All text is inserted with textContent, never as HTML.
"use strict";

(function () {
  var API = "https://api.github.com/repos/boyax18/NetVoice/releases/latest";
  var PERMANENT_APK = "https://github.com/boyax18/NetVoice/releases/latest/download/netvoice.apk";
  var STABLE_TAG = /^v\d{1,4}\.\d{1,4}\.\d{1,4}$/;

  function el(id) { return document.getElementById(id); }

  function setText(id, text) { el(id).textContent = text; }

  function formatSize(bytes) {
    return bytes >= 1048576 ? (bytes / 1048576).toFixed(1) + " MB" : Math.round(bytes / 1024) + " KB";
  }

  function noRelease(message) {
    setText("release-status", message);
    el("release-facts").hidden = true;
    var button = el("download-button");
    button.classList.add("disabled");
    button.setAttribute("aria-disabled", "true");
    button.removeAttribute("href");
    button.textContent = "Not available yet";
    setText("release-notes", "No stable NetVoice release has been published yet.");
  }

  function unavailable() {
    // GitHub's API is unreachable or rate-limited for this visitor; the permanent link still works.
    setText("release-status", "Release details are unavailable right now. The button downloads the latest stable release.");
    el("download-button").href = PERMANENT_APK;
  }

  function show(release) {
    var asset = (release.assets || []).filter(function (a) { return a.name === "netvoice.apk"; })[0];
    if (release.draft || release.prerelease || !STABLE_TAG.test(release.tag_name || "") || !asset) {
      noRelease("No approved stable release with netvoice.apk has been published yet.");
      return;
    }
    var version = release.tag_name.replace(/^v/, "");
    setText("release-status", "NetVoice " + version + " is the latest approved stable release.");
    setText("release-version", "NetVoice " + version);
    setText("release-date", new Date(release.published_at).toLocaleDateString(undefined,
      { year: "numeric", month: "long", day: "numeric" }));
    setText("release-size", "(" + formatSize(asset.size) + ")");
    var digest = typeof asset.digest === "string" && asset.digest.indexOf("sha256:") === 0 ? asset.digest.slice(7) : "";
    setText("release-sha", digest || "See SHA256SUMS.txt on the release page");
    el("release-facts").hidden = false;
    if (/^https:\/\/github\.com\/boyax18\/NetVoice\/releases\/download\/[^/]+\/netvoice\.apk$/.test(asset.browser_download_url)) {
      el("download-button").href = asset.browser_download_url;
    }
    el("download-button").textContent = "Download netvoice.apk (" + version + ")";
    if (/^https:\/\/github\.com\/boyax18\/NetVoice\/releases\/tag\//.test(release.html_url || "")) {
      el("release-page").href = release.html_url;
    }
    setText("release-notes", (release.body || "No release notes were provided.").trim());
  }

  var request = new XMLHttpRequest();
  request.open("GET", API);
  request.setRequestHeader("Accept", "application/vnd.github+json");
  request.timeout = 10000;
  request.onload = function () {
    if (request.status === 404) { noRelease("No stable NetVoice release has been published yet. Please check back soon."); return; }
    if (request.status !== 200) { unavailable(); return; }
    try { show(JSON.parse(request.responseText)); } catch (e) { unavailable(); }
  };
  request.onerror = unavailable;
  request.ontimeout = unavailable;
  request.send();
})();
