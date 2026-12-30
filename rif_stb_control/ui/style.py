APP_CSS = """
@keyframes liveBeacon {
    0%   { box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.60); }
    65%  { box-shadow: 0 0 12px 4px rgba(16, 185, 129, 0.18); }
    100% { box-shadow: 0 0 0 0 rgba(16, 185, 129, 0.0); }
}

@keyframes checkBlink {
    0%   { opacity: 1.0; }
    50%  { opacity: 0.45; }
    100% { opacity: 1.0; }
}

window {
    background-color: #090d14;
    color: #e8eef7;
}

headerbar {
    background-color: #0c111b;
    border-bottom: 1px solid rgba(148, 163, 184, 0.12);
    box-shadow: none;
    min-height: 48px;
    padding: 0 14px;
}

/* Left Sidebar — Sculpted Dark Slate */
.sidebar-rail {
    background: linear-gradient(180deg, #0e1420 0%, #0a0f18 100%);
    border-right: 1px solid rgba(148, 163, 184, 0.12);
    padding: 16px 12px 12px 12px;
}

.brand-name {
    font-size: 15.5px;
    font-weight: 800;
    color: #f8fafc;
    letter-spacing: -0.25px;
}

.brand-credit {
    font-size: 10.5px;
    color: #7dd3fc;
    font-weight: 600;
}

.brand-device {
    font-size: 11px;
    color: #64748b;
    font-weight: 600;
}

.sidebar-switcher {
    background: linear-gradient(180deg, #151e2e 0%, #101724 100%);
    border: 1px solid rgba(56, 189, 248, 0.22);
    border-radius: 12px;
    padding: 8px 10px;
}

.sidebar-section-label {
    font-size: 10px;
    font-weight: 800;
    color: #475569;
    letter-spacing: 1px;
    margin-top: 10px;
    margin-bottom: 4px;
    margin-left: 10px;
}

.nav-btn {
    background: transparent;
    border: 1px solid transparent;
    border-left: 3px solid transparent;
    border-radius: 11px;
    padding: 8px 11px;
    color: #94a3b8;
    font-weight: 600;
    font-size: 13px;
    transition: all 160ms ease;
}

.nav-btn:hover {
    background-color: rgba(148, 163, 184, 0.08);
    color: #f1f5f9;
}

.nav-btn-active {
    background: linear-gradient(90deg, rgba(56, 189, 248, 0.15) 0%, rgba(37, 99, 235, 0.06) 100%);
    border: 1px solid rgba(56, 189, 248, 0.24);
    border-left: 3px solid #38bdf8;
    color: #ffffff;
}

.nav-btn-offline {
    color: #64748b;
}

.nav-pill-ready {
    background-color: rgba(16, 185, 129, 0.15);
    border: 1px solid rgba(16, 185, 129, 0.40);
    color: #34d399;
    border-radius: 999px;
    padding: 2px 8px;
    font-size: 10px;
    font-weight: 700;
}

.nav-pill-offline {
    background-color: rgba(244, 63, 94, 0.14);
    border: 1px solid rgba(244, 63, 94, 0.38);
    color: #fb7185;
    border-radius: 999px;
    padding: 2px 8px;
    font-size: 10px;
    font-weight: 700;
}

.nav-pill-checking {
    background-color: rgba(245, 158, 11, 0.14);
    border: 1px solid rgba(245, 158, 11, 0.36);
    color: #fbbf24;
    border-radius: 999px;
    padding: 2px 8px;
    font-size: 10px;
    font-weight: 700;
}

.nav-dot-online {
    color: #10b981;
    font-size: 9px;
}

.nav-dot-offline {
    color: #f43f5e;
    font-size: 9px;
}

.nav-dot-checking {
    color: #f59e0b;
    font-size: 9px;
}

.sidebar-ts-card {
    background: linear-gradient(155deg, rgba(13, 148, 136, 0.14) 0%, #121a28 55%, #0e1522 100%);
    border: 1px solid rgba(45, 212, 191, 0.28);
    border-radius: 14px;
    padding: 10px 11px;
    margin-bottom: 6px;
}

.sidebar-ts-card-warn {
    background: linear-gradient(155deg, rgba(245, 158, 11, 0.12) 0%, #131926 60%, #0f1520 100%);
    border: 1px solid rgba(245, 158, 11, 0.34);
}

.sidebar-ts-card-off {
    background: linear-gradient(180deg, #131b29 0%, #0f1520 100%);
    border: 1px solid rgba(148, 163, 184, 0.16);
}

.ts-account-name {
    font-size: 12.5px;
    font-weight: 700;
    color: #f8fafc;
}

.ts-account-login {
    font-size: 11px;
    font-weight: 600;
    color: #7dd3fc;
}

.ts-meta-grid {
    background-color: rgba(9, 13, 20, 0.56);
    border: 1px solid rgba(148, 163, 184, 0.12);
    border-radius: 9px;
    padding: 6px 8px;
}

.ts-kv-k {
    font-size: 9.5px;
    font-weight: 700;
    color: #64748b;
    letter-spacing: 0.4px;
}

.ts-kv-v {
    font-family: monospace;
    font-size: 10.5px;
    font-weight: 700;
    color: #e2e8f0;
}

.sidebar-footer {
    background: linear-gradient(180deg, #131b29 0%, #0f1520 100%);
    border: 1px solid rgba(148, 163, 184, 0.14);
    border-radius: 14px;
    padding: 11px 12px;
}

/* Page Titles */
.page-title {
    font-size: 20px;
    font-weight: 800;
    color: #f8fafc;
    letter-spacing: -0.35px;
}

.page-subtitle {
    font-size: 12.5px;
    color: #7c8ca3;
}

/* Hero Container */
.hero-shell {
    background: linear-gradient(135deg, #121a29 0%, #0f1623 55%, #0c1522 100%);
    border: 1px solid rgba(56, 189, 248, 0.24);
    border-radius: 18px;
    box-shadow: 0 12px 30px rgba(0, 0, 0, 0.38);
}

.hero-shell-offline {
    border-color: rgba(244, 63, 94, 0.48);
    background: linear-gradient(135deg, #1b131d 0%, #14121b 55%, #11131c 100%);
}

.offline-banner {
    background: linear-gradient(90deg, rgba(244, 63, 94, 0.18) 0%, rgba(190, 18, 60, 0.10) 100%);
    border: 1px solid rgba(244, 63, 94, 0.44);
    border-radius: 14px;
    padding: 12px 16px;
}

.offline-banner-title {
    font-size: 13.5px;
    font-weight: 800;
    color: #fda4af;
}

.offline-banner-sub {
    font-size: 12px;
    color: #cbd5e1;
}

/* Modern Animated Loading Banner */
.loading-banner {
    background: linear-gradient(135deg, rgba(14, 165, 233, 0.13) 0%, rgba(16, 185, 129, 0.08) 100%);
    border: 1px solid rgba(56, 189, 248, 0.34);
    border-radius: 14px;
    padding: 12px 15px;
}

.loading-title {
    font-size: 13px;
    font-weight: 700;
    color: #e0f2fe;
}

.loading-sub {
    font-size: 11.5px;
    color: #94a3b8;
}

/* Modern Colored STB Switcher Dropdown Items */
.sw-dot-online {
    color: #10b981;
    font-size: 11px;
    text-shadow: 0 0 8px rgba(16, 185, 129, 0.75);
}

.sw-dot-offline {
    color: #f43f5e;
    font-size: 11px;
    text-shadow: 0 0 8px rgba(244, 63, 94, 0.65);
}

.sw-dot-unknown {
    color: #64748b;
    font-size: 11px;
}

.sw-name {
    font-size: 12.5px;
    font-weight: 700;
    color: #f8fafc;
}

.sw-ip {
    font-family: monospace;
    font-size: 10.5px;
    color: #7c8ca3;
}

.sw-pill-online {
    background-color: rgba(16, 185, 129, 0.18);
    border: 1px solid rgba(16, 185, 129, 0.45);
    color: #34d399;
    border-radius: 999px;
    padding: 1px 7px;
    font-size: 9.5px;
    font-weight: 700;
}

.sw-pill-offline {
    background-color: rgba(244, 63, 94, 0.16);
    border: 1px solid rgba(244, 63, 94, 0.42);
    color: #fb7185;
    border-radius: 999px;
    padding: 1px 7px;
    font-size: 9.5px;
    font-weight: 700;
}

.sw-pill-unknown {
    background-color: rgba(100, 116, 139, 0.18);
    border: 1px solid rgba(148, 163, 184, 0.28);
    color: #94a3b8;
    border-radius: 999px;
    padding: 1px 7px;
    font-size: 9.5px;
    font-weight: 600;
}

/* Redesigned "Aktif di Layar TV" Showcase Card & 3-Column Action Dock */
.now-showcase {
    background: linear-gradient(145deg, rgba(15, 23, 42, 0.85) 0%, rgba(11, 16, 26, 0.72) 100%);
    border: 1px solid rgba(148, 163, 184, 0.15);
    border-left: 3px solid #38bdf8;
    border-radius: 13px;
    padding: 12px 14px;
}

.now-showcase-ui {
    border-left-color: #10b981;
    background: linear-gradient(145deg, rgba(16, 185, 129, 0.08) 0%, rgba(11, 16, 26, 0.78) 60%);
}

.now-showcase-video {
    border-left-color: #f59e0b;
    background: linear-gradient(145deg, rgba(245, 158, 11, 0.09) 0%, rgba(11, 16, 26, 0.78) 60%);
}

.now-showcase-offline {
    border-left-color: #f43f5e;
    background: linear-gradient(145deg, rgba(244, 63, 94, 0.08) 0%, rgba(11, 16, 26, 0.78) 60%);
}

.now-pkg-chip {
    font-family: monospace;
    font-size: 11px;
    color: #93c5fd;
    background-color: rgba(15, 23, 42, 0.85);
    border: 1px solid rgba(56, 189, 248, 0.22);
    border-radius: 7px;
    padding: 2px 8px;
}

.now-video-notice {
    background-color: rgba(245, 158, 11, 0.10);
    border: 1px solid rgba(245, 158, 11, 0.28);
    border-radius: 10px;
    padding: 7px 10px;
    color: #fcd34d;
    font-size: 11.5px;
}

.now-dock-btn {
    border-radius: 11px;
    padding: 9px 12px;
    font-weight: 700;
    font-size: 12px;
    transition: all 150ms ease;
}

.now-dock-home {
    background: linear-gradient(180deg, rgba(56, 189, 248, 0.16) 0%, rgba(37, 99, 235, 0.10) 100%);
    border: 1px solid rgba(56, 189, 248, 0.34);
    color: #e0f2fe;
}

.now-dock-home:hover {
    background: linear-gradient(180deg, rgba(56, 189, 248, 0.26) 0%, rgba(37, 99, 235, 0.18) 100%);
    border-color: rgba(125, 211, 252, 0.55);
}

.now-dock-stop {
    background: linear-gradient(180deg, rgba(244, 63, 94, 0.18) 0%, rgba(190, 18, 60, 0.10) 100%);
    border: 1px solid rgba(244, 63, 94, 0.38);
    color: #fecdd3;
}

.now-dock-stop:hover {
    background: linear-gradient(180deg, rgba(244, 63, 94, 0.28) 0%, rgba(190, 18, 60, 0.20) 100%);
    border-color: rgba(251, 113, 133, 0.60);
}

.now-dock-rec {
    background: linear-gradient(180deg, rgba(20, 184, 166, 0.15) 0%, rgba(15, 23, 42, 0.65) 100%);
    border: 1px solid rgba(45, 212, 191, 0.32);
    color: #ccfbf1;
}

.now-dock-rec:hover {
    background: linear-gradient(180deg, rgba(20, 184, 166, 0.26) 0%, rgba(15, 23, 42, 0.78) 100%);
    border-color: rgba(94, 234, 212, 0.55);
}

.now-dock-rec-active {
    background: linear-gradient(135deg, #e11d48 0%, #be123c 100%);
    border: 1px solid rgba(251, 113, 133, 0.55);
    color: #ffffff;
}

.now-recent-sep {
    border-top: 1px solid rgba(148, 163, 184, 0.12);
    padding-top: 8px;
    margin-top: 2px;
}

button:disabled {
    opacity: 0.40;
}

.hero-content {
    padding: 20px 22px;
}

/* Sculpted Glass-Slate Cards */
.surface-card {
    background: linear-gradient(180deg, #151d2b 0%, #111722 100%);
    border: 1px solid rgba(148, 163, 184, 0.14);
    border-top-color: rgba(203, 213, 225, 0.20);
    border-radius: 16px;
    padding: 16px 18px;
    box-shadow: 0 8px 22px rgba(0, 0, 0, 0.24);
    transition: border-color 180ms ease;
}

.surface-card:hover {
    border-color: rgba(56, 189, 248, 0.28);
}

.surface-card-tight {
    background: linear-gradient(180deg, #141c29 0%, #101621 100%);
    border: 1px solid rgba(148, 163, 184, 0.13);
    border-top-color: rgba(203, 213, 225, 0.18);
    border-radius: 16px;
    padding: 14px 16px;
}

.batch-bar {
    background: linear-gradient(90deg, rgba(37, 99, 235, 0.18) 0%, rgba(13, 148, 136, 0.14) 100%);
    border: 1px solid rgba(56, 189, 248, 0.34);
    border-radius: 14px;
    padding: 10px 14px;
}

.fleet-row-active {
    background-color: rgba(56, 189, 248, 0.08);
    border-left: 3px solid #38bdf8;
}

.card-kicker {
    font-size: 10.5px;
    font-weight: 800;
    color: #64748b;
    letter-spacing: 0.8px;
}

.card-title {
    font-size: 14.5px;
    font-weight: 700;
    color: #f1f5f9;
}

.card-muted {
    font-size: 12px;
    color: #8293aa;
}

.mono-chip {
    font-family: monospace;
    font-size: 11.5px;
    color: #cbd5e1;
    background-color: rgba(15, 23, 42, 0.72);
    border: 1px solid rgba(148, 163, 184, 0.20);
    border-radius: 8px;
    padding: 3px 9px;
}

/* Colored Squircle Icon Badges (Dead-Center) */
.icon-badge {
    min-width: 36px;
    min-height: 36px;
    border-radius: 10px;
    padding: 0;
}

.icon-badge-sm {
    min-width: 28px;
    min-height: 28px;
    border-radius: 8px;
    padding: 0;
}

.ico-sky {
    background-color: rgba(56, 189, 248, 0.16);
    border: 1px solid rgba(56, 189, 248, 0.34);
    color: #38bdf8;
}

.ico-emerald {
    background-color: rgba(16, 185, 129, 0.16);
    border: 1px solid rgba(16, 185, 129, 0.34);
    color: #34d399;
}

.ico-amber {
    background-color: rgba(245, 158, 11, 0.16);
    border: 1px solid rgba(245, 158, 11, 0.34);
    color: #fbbf24;
}

.ico-coral {
    background-color: rgba(244, 63, 94, 0.16);
    border: 1px solid rgba(244, 63, 94, 0.34);
    color: #fb7185;
}

.ico-teal {
    background-color: rgba(20, 184, 166, 0.16);
    border: 1px solid rgba(20, 184, 166, 0.34);
    color: #2dd4bf;
}

.ico-blue {
    background-color: rgba(59, 130, 246, 0.16);
    border: 1px solid rgba(59, 130, 246, 0.34);
    color: #60a5fa;
}

/* Tactile Control Center Tiles */
.tile-btn {
    background: linear-gradient(180deg, #182132 0%, #141c2a 100%);
    border: 1px solid rgba(148, 163, 184, 0.15);
    border-radius: 13px;
    padding: 10px 12px;
    color: #e2e8f0;
    transition: all 160ms ease;
}

.tile-btn:hover {
    background: linear-gradient(180deg, #1e2a3f 0%, #192336 100%);
    border-color: rgba(56, 189, 248, 0.36);
    box-shadow: 0 6px 16px rgba(0, 0, 0, 0.25);
}

.tile-btn-danger {
    background: linear-gradient(180deg, rgba(244, 63, 94, 0.12) 0%, rgba(190, 18, 60, 0.08) 100%);
    border: 1px solid rgba(244, 63, 94, 0.28);
    border-radius: 13px;
    padding: 10px 12px;
    color: #fecdd3;
    transition: all 160ms ease;
}

.tile-btn-danger:hover {
    background: linear-gradient(180deg, rgba(244, 63, 94, 0.22) 0%, rgba(190, 18, 60, 0.16) 100%);
    border-color: rgba(244, 63, 94, 0.50);
}

.tile-title {
    font-size: 12.5px;
    font-weight: 700;
    color: #f1f5f9;
}

.tile-sub {
    font-size: 10.5px;
    color: #7c8ca3;
}

/* Status Indicators */
.dot-online {
    color: #10b981;
    font-weight: 800;
}

.dot-offline {
    color: #f43f5e;
    font-weight: 800;
}

.dot-checking {
    color: #f59e0b;
    font-weight: 800;
    animation: checkBlink 1.0s ease-in-out infinite;
}

.badge-online {
    background-color: rgba(16, 185, 129, 0.15);
    border: 1px solid rgba(16, 185, 129, 0.45);
    color: #34d399;
    border-radius: 999px;
    padding: 4px 12px;
    font-size: 11.5px;
    font-weight: 700;
    animation: liveBeacon 2.6s ease-in-out infinite;
}

.badge-offline {
    background-color: rgba(244, 63, 94, 0.14);
    border: 1px solid rgba(244, 63, 94, 0.40);
    color: #fb7185;
    border-radius: 999px;
    padding: 4px 12px;
    font-size: 11.5px;
    font-weight: 700;
}

.badge-checking {
    background-color: rgba(245, 158, 11, 0.14);
    border: 1px solid rgba(245, 158, 11, 0.40);
    color: #fbbf24;
    border-radius: 999px;
    padding: 4px 12px;
    font-size: 11.5px;
    font-weight: 700;
    animation: checkBlink 1.1s ease-in-out infinite;
}

.badge-neutral {
    background-color: rgba(30, 41, 59, 0.85);
    border: 1px solid rgba(148, 163, 184, 0.22);
    color: #94a3b8;
    border-radius: 999px;
    padding: 4px 10px;
    font-size: 11px;
    font-weight: 600;
}

.badge-amber {
    background-color: rgba(245, 158, 11, 0.14);
    border: 1px solid rgba(245, 158, 11, 0.36);
    color: #fbbf24;
    border-radius: 999px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 700;
}

.badge-user {
    background-color: rgba(56, 189, 248, 0.14);
    border: 1px solid rgba(56, 189, 248, 0.32);
    color: #7dd3fc;
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 10.5px;
    font-weight: 700;
}

.badge-system {
    background-color: rgba(71, 85, 105, 0.25);
    border: 1px solid rgba(100, 116, 139, 0.30);
    color: #94a3b8;
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 10.5px;
    font-weight: 600;
}

.version-pill {
    font-family: monospace;
    font-size: 11px;
    color: #93c5fd;
    background-color: rgba(15, 23, 42, 0.80);
    border: 1px solid rgba(59, 130, 246, 0.24);
    border-radius: 6px;
    padding: 2px 7px;
}

.app-icon-frame {
    border-radius: 10px;
    background-color: rgba(15, 23, 42, 0.85);
    border: 1px solid rgba(148, 163, 184, 0.18);
}

.app-mono-lbl {
    font-size: 12.5px;
    font-weight: 800;
    letter-spacing: 0.4px;
}

/* Accent Buttons */
.btn-primary {
    background: linear-gradient(135deg, #2563eb 0%, #0284c7 100%);
    color: #ffffff;
    font-weight: 700;
    font-size: 13px;
    border-radius: 11px;
    padding: 9px 15px;
    border: 1px solid rgba(125, 211, 252, 0.35);
    box-shadow: 0 4px 14px rgba(2, 132, 199, 0.32);
    transition: all 160ms ease;
}

.btn-primary:hover {
    background: linear-gradient(135deg, #3b82f6 0%, #0ea5e9 100%);
    box-shadow: 0 6px 20px rgba(14, 165, 233, 0.42);
}

.btn-emerald {
    background: linear-gradient(135deg, #059669 0%, #0d9488 100%);
    color: #ffffff;
    font-weight: 700;
    font-size: 13px;
    border-radius: 11px;
    padding: 9px 15px;
    border: 1px solid rgba(110, 231, 183, 0.32);
    box-shadow: 0 4px 14px rgba(13, 148, 136, 0.28);
    transition: all 160ms ease;
}

.btn-emerald:hover {
    background: linear-gradient(135deg, #10b981 0%, #14b8a6 100%);
    box-shadow: 0 6px 20px rgba(20, 184, 166, 0.38);
}

.btn-secondary {
    background-color: #192232;
    color: #e2e8f0;
    font-weight: 600;
    font-size: 12.5px;
    border-radius: 10px;
    padding: 8px 12px;
    border: 1px solid rgba(148, 163, 184, 0.20);
    transition: all 150ms ease;
}

.btn-secondary:hover {
    background-color: #222e43;
    border-color: rgba(56, 189, 248, 0.36);
}

.btn-danger {
    background-color: rgba(244, 63, 94, 0.14);
    color: #fda4af;
    font-weight: 600;
    font-size: 12.5px;
    border-radius: 10px;
    padding: 8px 12px;
    border: 1px solid rgba(244, 63, 94, 0.34);
    transition: all 150ms ease;
}

.btn-danger:hover {
    background-color: rgba(244, 63, 94, 0.26);
}

.btn-danger-solid {
    background: linear-gradient(135deg, #e11d48 0%, #be123c 100%);
    color: #ffffff;
    font-weight: 700;
    font-size: 13px;
    border-radius: 11px;
    padding: 9px 15px;
    border: none;
}

/* Segmented Filter */
.seg-container {
    background-color: #0b1019;
    border: 1px solid rgba(148, 163, 184, 0.16);
    border-radius: 11px;
    padding: 3px;
}

.seg-btn {
    background: transparent;
    border: none;
    border-radius: 8px;
    padding: 6px 13px;
    color: #8293aa;
    font-weight: 600;
    font-size: 12px;
    transition: all 150ms ease;
}

.seg-btn:hover {
    color: #f1f5f9;
}

.seg-btn-active {
    background: linear-gradient(135deg, #1e3a5f 0%, #172a46 100%);
    color: #7dd3fc;
}

.now-app-title {
    font-size: 19px;
    font-weight: 800;
    color: #f8fafc;
    letter-spacing: -0.2px;
}

.recent-chip {
    background-color: rgba(30, 41, 59, 0.72);
    border: 1px solid rgba(148, 163, 184, 0.18);
    border-radius: 8px;
    padding: 4px 9px;
    min-height: 28px;
    font-size: 11.5px;
    color: #cbd5e1;
    transition: all 150ms ease;
}

.mini-app-badge {
    min-width: 18px;
    min-height: 18px;
    border-radius: 5px;
    font-size: 10px;
    font-weight: 800;
    padding: 0;
}

.recent-chip:hover {
    background-color: rgba(56, 189, 248, 0.18);
    border-color: rgba(56, 189, 248, 0.40);
    color: #ffffff;
}

.progress-clean trough {
    min-height: 9px;
    border-radius: 99px;
    background-color: #1a2333;
}

.progress-clean progress {
    min-height: 9px;
    border-radius: 99px;
    background: linear-gradient(90deg, #0284c7 0%, #14b8a6 60%, #10b981 100%);
}

.result-ok {
    background-color: rgba(16, 185, 129, 0.12);
    border: 1px solid rgba(16, 185, 129, 0.36);
    border-radius: 11px;
    padding: 10px 14px;
    color: #34d399;
    font-weight: 600;
    font-size: 12.5px;
}

.result-err {
    background-color: rgba(244, 63, 94, 0.12);
    border: 1px solid rgba(244, 63, 94, 0.36);
    border-radius: 11px;
    padding: 10px 14px;
    color: #fb7185;
    font-weight: 600;
    font-size: 12.5px;
}

.dpad-btn {
    min-width: 58px;
    min-height: 50px;
    border-radius: 13px;
    background-color: #192232;
    border: 1px solid rgba(148, 163, 184, 0.20);
    color: #e2e8f0;
    font-weight: 700;
    transition: all 140ms ease;
}

.dpad-btn:hover {
    background-color: #233047;
    border-color: rgba(56, 189, 248, 0.42);
}

.dpad-ok {
    min-width: 62px;
    min-height: 54px;
    border-radius: 15px;
    background: linear-gradient(135deg, #2563eb 0%, #0284c7 100%);
    color: #ffffff;
    font-weight: 800;
    border: 1px solid rgba(125, 211, 252, 0.38);
    box-shadow: 0 4px 16px rgba(2, 132, 199, 0.35);
    transition: all 140ms ease;
}

.dpad-ok:hover {
    background: linear-gradient(135deg, #3b82f6 0%, #0ea5e9 100%);
}

.log-box {
    background-color: #070b11;
    border: 1px solid rgba(148, 163, 184, 0.12);
    border-radius: 11px;
    padding: 8px 10px;
    font-family: monospace;
    font-size: 11.5px;
    color: #94a3b8;
}

.list-row-pad {
    padding: 9px 12px;
}

.path-chip {
    font-family: monospace;
    font-size: 12px;
    color: #7dd3fc;
    background-color: #090e17;
    border: 1px solid rgba(56, 189, 248, 0.20);
    border-radius: 9px;
    padding: 6px 11px;
}

.kv-key {
    font-size: 11px;
    color: #64748b;
    font-weight: 600;
}

.kv-val {
    font-size: 12.5px;
    font-family: monospace;
    color: #e2e8f0;
    font-weight: 600;
}

/* v7.0 Modern Lock Hero, Billing KPIs, Update Banner & Sub-Panels */
.lock-hero-open {
    background: linear-gradient(135deg, rgba(16, 185, 129, 0.14) 0%, rgba(15, 23, 38, 0.96) 55%, rgba(14, 165, 233, 0.10) 100%);
    border: 1px solid rgba(16, 185, 129, 0.34);
    border-radius: 18px;
    padding: 18px 20px;
}

.lock-hero-locked {
    background: linear-gradient(135deg, rgba(244, 63, 94, 0.22) 0%, rgba(28, 14, 22, 0.96) 55%, rgba(245, 158, 11, 0.12) 100%);
    border: 1px solid rgba(244, 63, 94, 0.48);
    border-radius: 18px;
    padding: 18px 20px;
}

.timer-big-display {
    font-family: monospace;
    font-size: 26px;
    font-weight: 800;
    color: #f8fafc;
    letter-spacing: 0.5px;
    background-color: rgba(9, 14, 23, 0.78);
    border: 1px solid rgba(245, 158, 11, 0.28);
    border-radius: 12px;
    padding: 10px 14px;
}

.kpi-card {
    background: linear-gradient(180deg, rgba(20, 29, 46, 0.96) 0%, rgba(13, 19, 31, 0.98) 100%);
    border: 1px solid rgba(148, 163, 184, 0.16);
    border-radius: 15px;
    padding: 14px 16px;
}

.kpi-danger {
    background: linear-gradient(145deg, rgba(244, 63, 94, 0.18) 0%, rgba(15, 22, 36, 0.96) 100%);
    border-color: rgba(244, 63, 94, 0.38);
}

.kpi-amber {
    background: linear-gradient(145deg, rgba(245, 158, 11, 0.16) 0%, rgba(15, 22, 36, 0.96) 100%);
    border-color: rgba(245, 158, 11, 0.36);
}

.kpi-emerald {
    background: linear-gradient(145deg, rgba(16, 185, 129, 0.16) 0%, rgba(15, 22, 36, 0.96) 100%);
    border-color: rgba(16, 185, 129, 0.36);
}

.kpi-sky {
    background: linear-gradient(145deg, rgba(56, 189, 248, 0.16) 0%, rgba(15, 22, 36, 0.96) 100%);
    border-color: rgba(56, 189, 248, 0.34);
}

.kpi-num {
    font-size: 24px;
    font-weight: 800;
    color: #f8fafc;
}

.kpi-sub {
    font-size: 11.5px;
    color: #94a3b8;
    font-weight: 600;
}

.nav-badge-danger {
    background-color: rgba(244, 63, 94, 0.24);
    border: 1px solid rgba(244, 63, 94, 0.55);
    color: #fda4af;
    border-radius: 999px;
    padding: 1px 7px;
    font-size: 10.5px;
    font-weight: 800;
}

.update-banner {
    background: linear-gradient(135deg, rgba(14, 165, 233, 0.20) 0%, rgba(16, 185, 129, 0.16) 100%);
    border: 1px solid rgba(56, 189, 248, 0.42);
    border-radius: 14px;
    padding: 10px 14px;
}

.sub-panel {
    background-color: rgba(9, 14, 23, 0.72);
    border: 1px solid rgba(148, 163, 184, 0.14);
    border-radius: 13px;
    padding: 12px 14px;
}

.mode-pill {
    background-color: rgba(15, 23, 42, 0.85);
    border: 1px solid rgba(148, 163, 184, 0.20);
    color: #94a3b8;
    border-radius: 10px;
    padding: 7px 12px;
    font-size: 12px;
    font-weight: 700;
}

.mode-pill:hover {
    border-color: rgba(56, 189, 248, 0.42);
    color: #e2e8f0;
}

.mode-pill-active {
    background: linear-gradient(135deg, rgba(37, 99, 235, 0.28) 0%, rgba(2, 132, 199, 0.24) 100%);
    border-color: rgba(56, 189, 248, 0.62);
    color: #e0f2fe;
}

/* v7.2 Modern Top Bar Update Pill & Aesthetic Updates Page */
.header-update-btn {
    background: linear-gradient(135deg, #0284c7 0%, #059669 100%);
    color: #ffffff;
    font-weight: 700;
    font-size: 12px;
    border-radius: 999px;
    padding: 5px 14px;
    border: 1px solid rgba(110, 231, 183, 0.48);
    box-shadow: 0 3px 14px rgba(14, 165, 233, 0.34);
    transition: all 160ms ease;
}

.header-update-btn:hover {
    background: linear-gradient(135deg, #0ea5e9 0%, #10b981 100%);
    box-shadow: 0 5px 18px rgba(16, 185, 129, 0.44);
}

.header-refresh-btn {
    background-color: rgba(25, 34, 50, 0.92);
    color: #e2e8f0;
    font-weight: 600;
    font-size: 12px;
    border-radius: 999px;
    padding: 5px 13px;
    border: 1px solid rgba(148, 163, 184, 0.24);
    transition: all 150ms ease;
}

.header-refresh-btn:hover {
    background-color: #233047;
    border-color: rgba(56, 189, 248, 0.45);
    color: #ffffff;
}

.update-hero-latest {
    background: linear-gradient(135deg, rgba(16, 185, 129, 0.16) 0%, rgba(15, 23, 38, 0.96) 55%, rgba(14, 165, 233, 0.12) 100%);
    border: 1px solid rgba(16, 185, 129, 0.36);
    border-radius: 18px;
    padding: 20px 22px;
}

.update-hero-avail {
    background: linear-gradient(135deg, rgba(14, 165, 233, 0.24) 0%, rgba(15, 23, 38, 0.96) 55%, rgba(16, 185, 129, 0.18) 100%);
    border: 1px solid rgba(56, 189, 248, 0.52);
    border-radius: 18px;
    padding: 20px 22px;
}

.release-item {
    background-color: rgba(15, 23, 38, 0.72);
    border: 1px solid rgba(148, 163, 184, 0.13);
    border-radius: 12px;
    padding: 12px 14px;
}

.release-bullet {
    color: #38bdf8;
    font-size: 14px;
    font-weight: 900;
}

.release-title {
    font-size: 13px;
    font-weight: 700;
    color: #f1f5f9;
}

.release-desc {
    font-size: 12px;
    color: #94a3b8;
}

/* v8.0 Highlighted Uptime Pill & APK Inspector Badges */
.chip-uptime {
    font-family: "JetBrains Mono", "Fira Code", monospace;
    font-size: 11.5px;
    font-weight: 700;
    color: #6ee7b7;
    background: linear-gradient(135deg, rgba(16, 185, 129, 0.22) 0%, rgba(14, 165, 233, 0.16) 100%);
    border: 1px solid rgba(52, 211, 153, 0.48);
    border-radius: 999px;
    padding: 3px 11px;
}

.apk-cmp-update {
    background-color: rgba(16, 185, 129, 0.18);
    border: 1px solid rgba(52, 211, 153, 0.50);
    color: #34d399;
    border-radius: 999px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 700;
}

.apk-cmp-same {
    background-color: rgba(56, 189, 248, 0.16);
    border: 1px solid rgba(56, 189, 248, 0.45);
    color: #7dd3fc;
    border-radius: 999px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 700;
}

.apk-cmp-warn {
    background-color: rgba(244, 63, 94, 0.18);
    border: 1px solid rgba(251, 113, 133, 0.52);
    color: #fda4af;
    border-radius: 999px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 700;
}

.apk-cmp-new {
    background-color: rgba(168, 85, 247, 0.18);
    border: 1px solid rgba(192, 132, 252, 0.48);
    color: #d8b4fe;
    border-radius: 999px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 700;
}

/* ---------- Traktir Kopi QRIS Support Popup ---------- */
.support-shell {
    background-color: #0b1120;
}

.support-card {
    background: linear-gradient(155deg, rgba(16, 25, 43, 0.98) 0%, rgba(11, 17, 32, 0.99) 100%);
    border: 1px solid rgba(56, 189, 248, 0.24);
    border-radius: 20px;
    padding: 22px 24px;
}

.support-gratis-pill {
    background-color: rgba(16, 185, 129, 0.16);
    border: 1px solid rgba(52, 211, 153, 0.45);
    color: #34d399;
    border-radius: 999px;
    padding: 4px 12px;
    font-size: 11px;
    font-weight: 800;
    letter-spacing: 0.7px;
}

.support-title {
    font-size: 21px;
    font-weight: 800;
    color: #f8fafc;
}

.support-body {
    font-size: 13px;
    color: #cbd5e1;
}

.support-note {
    background-color: rgba(56, 189, 248, 0.08);
    border: 1px solid rgba(56, 189, 248, 0.22);
    border-radius: 12px;
    padding: 10px 12px;
    color: #93c5fd;
    font-size: 12px;
}

.support-qris-frame {
    background-color: #ffffff;
    border-radius: 16px;
    padding: 8px;
    border: 2px solid rgba(148, 163, 184, 0.25);
    transition: border-color 140ms ease;
}

.support-qris-frame:hover {
    border-color: #38bdf8;
}

.support-qris-btn {
    background: transparent;
    border: none;
    padding: 0;
    box-shadow: none;
}

.support-qris-cap {
    font-size: 11px;
    color: #93c5fd;
    font-weight: 600;
}

/* ---------- Wallpaper Studio Page ---------- */
.wp-bezel {
    background-color: #060a12;
    border: 2px solid rgba(56, 189, 248, 0.26);
    border-radius: 16px;
    padding: 6px;
}

.wp-preset-card {
    background-color: rgba(15, 23, 42, 0.85);
    border: 1px solid rgba(148, 163, 184, 0.16);
    border-radius: 14px;
    padding: 10px;
}

.wp-preset-card:hover {
    border-color: rgba(56, 189, 248, 0.50);
    background-color: rgba(20, 32, 56, 0.94);
}

.wp-thumb-frame {
    background-color: #060a12;
    border-radius: 10px;
    border: 1px solid rgba(148, 163, 184, 0.14);
}

.wp-safe-note {
    background-color: rgba(16, 185, 129, 0.10);
    border: 1px solid rgba(52, 211, 153, 0.30);
    border-radius: 11px;
    padding: 9px 12px;
    color: #6ee7b7;
    font-size: 11.5px;
}

.wp-preview-overlay {
    background-color: rgba(6, 10, 18, 0.86);
    border-radius: 10px;
    padding: 16px;
}

.wp-preview-title {
    font-size: 13px;
    font-weight: 700;
    color: #f1f5f9;
}

.wp-preview-sub {
    font-size: 11.5px;
    color: #93c5fd;
    font-variant-numeric: tabular-nums;
}

.wp-preview-progress trough {
    min-height: 6px;
    border-radius: 99px;
    background-color: rgba(148, 163, 184, 0.18);
}

.wp-preview-progress progress {
    min-height: 6px;
    border-radius: 99px;
    background: linear-gradient(90deg, #0ea5e9 0%, #10b981 100%);
}

/* ---------- Modern Scrcpy Launch Loading Overlay ---------- */
.scrcpy-launch-backdrop {
    background-color: rgba(4, 8, 16, 0.72);
}

.scrcpy-launch-card {
    background: linear-gradient(155deg, rgba(15, 23, 42, 0.97) 0%, rgba(10, 18, 34, 0.98) 100%);
    border: 1px solid rgba(56, 189, 248, 0.42);
    border-radius: 20px;
    padding: 24px 28px;
    box-shadow: 0 22px 60px rgba(0, 0, 0, 0.65), 0 0 0 1px rgba(56, 189, 248, 0.12);
}

.scrcpy-launch-title {
    font-size: 17px;
    font-weight: 800;
    color: #f8fafc;
}

.scrcpy-launch-stage {
    font-size: 12.5px;
    font-weight: 600;
    color: #38bdf8;
}

.scrcpy-launch-sub {
    font-size: 11.5px;
    color: #94a3b8;
}

.scrcpy-launch-plan {
    background-color: rgba(56, 189, 248, 0.12);
    border: 1px solid rgba(56, 189, 248, 0.30);
    border-radius: 99px;
    padding: 3px 11px;
    font-size: 11px;
    font-weight: 700;
    color: #7dd3fc;
}

.scrcpy-launch-timer {
    font-size: 11.5px;
    font-weight: 700;
    color: #6ee7b7;
    font-variant-numeric: tabular-nums;
}

.now-fix-btn {
    background: linear-gradient(135deg, #f59e0b 0%, #d97706 100%);
    color: #0b1120;
    font-weight: 800;
    font-size: 11.5px;
    border-radius: 8px;
    padding: 4px 11px;
    border: none;
}

.now-fix-btn:hover {
    background: linear-gradient(135deg, #fbbf24 0%, #f59e0b 100%);
}

/* ---------- Responsive Shell & Wrapping Containers ---------- */
.sidebar-toggle-btn {
    background-color: rgba(148, 163, 184, 0.10);
    border: 1px solid rgba(148, 163, 184, 0.22);
    border-radius: 9px;
    padding: 4px 9px;
    color: #e2e8f0;
}

.sidebar-toggle-btn:hover {
    background-color: rgba(56, 189, 248, 0.16);
    border-color: rgba(56, 189, 248, 0.42);
    color: #ffffff;
}

.wrap-flow,
.wrap-flow flowboxchild {
    background: transparent;
    border: none;
    padding: 0;
    margin: 0;
    min-width: 0;
}

.wrap-flow flowboxchild:hover,
.wrap-flow flowboxchild:selected,
.wrap-flow flowboxchild:focus {
    background: transparent;
    box-shadow: none;
    outline: none;
}
"""
