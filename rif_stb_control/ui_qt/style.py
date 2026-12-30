APP_QSS = """
* {
    font-family: "Segoe UI Variable", "Segoe UI", "Inter", sans-serif;
    color: #e8eef7;
}

QMainWindow, QDialog, QWidget#RootCanvas {
    background-color: #090d14;
}

QScrollArea, QScrollArea > QWidget > QWidget {
    background: transparent;
    border: none;
}

/* Scrollbars */
QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 4px 2px;
}
QScrollBar::handle:vertical {
    background: rgba(148, 163, 184, 0.25);
    border-radius: 4px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: rgba(56, 189, 248, 0.45);
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
QScrollBar:horizontal {
    background: transparent;
    height: 7px;
    margin: 2px 4px;
}
QScrollBar::handle:horizontal {
    background: rgba(148, 163, 184, 0.25);
    border-radius: 3px;
    min-width: 28px;
}
QScrollBar::handle:horizontal:hover {
    background: rgba(56, 189, 248, 0.45);
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}

/* Top Header Bar */
QFrame#TopBar {
    background-color: #0c111b;
    border-bottom: 1px solid rgba(148, 163, 184, 0.14);
}
QPushButton[btn="sidebarToggle"] {
    background-color: rgba(148, 163, 184, 0.10);
    border: 1px solid rgba(148, 163, 184, 0.22);
    border-radius: 8px;
    color: #e2e8f0;
    font-size: 14px;
    font-weight: 700;
    padding: 3px 9px;
}
QPushButton[btn="sidebarToggle"]:hover {
    background-color: rgba(56, 189, 248, 0.18);
    border-color: rgba(56, 189, 248, 0.45);
    color: #ffffff;
}
QLabel#HeaderTitle {
    font-size: 14px;
    font-weight: 700;
    color: #f8fafc;
}

/* Left Sidebar */
QFrame#Sidebar {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0e1420, stop:1 #0a0f18);
    border-right: 1px solid rgba(148, 163, 184, 0.14);
}

QLabel#BrandName {
    font-size: 15px;
    font-weight: 800;
    color: #f8fafc;
}
QLabel#BrandCredit {
    font-size: 10.5px;
    font-weight: 600;
    color: #7dd3fc;
}
QLabel#SectionLabel {
    font-size: 9.5px;
    font-weight: 800;
    color: #475569;
    letter-spacing: 0.9px;
    padding-left: 8px;
    padding-top: 5px;
}

QFrame#SwitcherBox {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #151e2e, stop:1 #101724);
    border: 1px solid rgba(56, 189, 248, 0.24);
    border-radius: 11px;
}

QFrame#TailscaleCard {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(13, 148, 136, 0.16), stop:0.55 #121a28, stop:1 #0e1522);
    border: 1px solid rgba(45, 212, 191, 0.30);
    border-radius: 12px;
}
QFrame#TailscaleCard[tsState="warn"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(245, 158, 11, 0.14), stop:0.6 #131926, stop:1 #0f1520);
    border: 1px solid rgba(245, 158, 11, 0.36);
}
QFrame#TailscaleCard[tsState="off"] {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #131b29, stop:1 #0f1520);
    border: 1px solid rgba(148, 163, 184, 0.16);
}
QFrame#TailscaleMetaGrid {
    background-color: rgba(9, 13, 20, 0.58);
    border: 1px solid rgba(148, 163, 184, 0.12);
    border-radius: 8px;
}
QLabel[role="tsName"] {
    font-size: 12px;
    font-weight: 700;
    color: #f8fafc;
}
QLabel[role="tsLogin"] {
    font-size: 10.5px;
    font-weight: 600;
    color: #7dd3fc;
}
QLabel[role="tsKvK"] {
    font-size: 9px;
    font-weight: 700;
    color: #64748b;
    letter-spacing: 0.4px;
}
QLabel[role="tsKvV"] {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 10.5px;
    font-weight: 700;
    color: #e2e8f0;
}

QFrame#SidebarFooter {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #131b29, stop:1 #0f1520);
    border: 1px solid rgba(148, 163, 184, 0.15);
    border-radius: 12px;
}

QPushButton[navBtn="true"] {
    text-align: left;
    background: transparent;
    border: 1px solid transparent;
    border-left: 3px solid transparent;
    border-radius: 9px;
    padding: 6px 10px;
    color: #94a3b8;
    font-size: 12px;
    font-weight: 600;
}
QPushButton[navBtn="true"]:hover {
    background-color: rgba(148, 163, 184, 0.09);
    color: #f1f5f9;
}
QPushButton[navBtn="true"][active="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(56, 189, 248, 0.16), stop:1 rgba(37, 99, 235, 0.06));
    border: 1px solid rgba(56, 189, 248, 0.24);
    border-left: 3px solid #38bdf8;
    color: #ffffff;
}
QPushButton[navBtn="true"][offlineNav="true"] {
    color: #64748b;
}
QPushButton[navBtn="true"][offlineNav="true"]:hover {
    color: #cbd5e1;
}

QLabel[navPill="ready"] {
    background-color: rgba(16, 185, 129, 0.16);
    border: 1px solid rgba(16, 185, 129, 0.42);
    color: #34d399;
    border-radius: 9px;
    padding: 1px 7px;
    font-size: 10px;
    font-weight: 700;
}
QLabel[navPill="offline"] {
    background-color: rgba(244, 63, 94, 0.16);
    border: 1px solid rgba(244, 63, 94, 0.42);
    color: #fb7185;
    border-radius: 9px;
    padding: 1px 7px;
    font-size: 10px;
    font-weight: 700;
}
QLabel[navPill="checking"] {
    background-color: rgba(245, 158, 11, 0.15);
    border: 1px solid rgba(245, 158, 11, 0.38);
    color: #fbbf24;
    border-radius: 9px;
    padding: 1px 7px;
    font-size: 10px;
    font-weight: 700;
}

/* Cards */
QFrame[card="surface"] {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #151d2b, stop:1 #111722);
    border: 1px solid rgba(148, 163, 184, 0.16);
    border-radius: 15px;
}
QFrame[card="hero"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #121a29, stop:0.6 #0f1623, stop:1 #0c1522);
    border: 1px solid rgba(56, 189, 248, 0.28);
    border-radius: 17px;
}
QFrame[card="heroOffline"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1b121c, stop:0.6 #15111b, stop:1 #121118);
    border: 1px solid rgba(244, 63, 94, 0.48);
    border-radius: 17px;
}
QFrame[card="offlineBanner"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(244, 63, 94, 0.18), stop:1 rgba(190, 18, 60, 0.10));
    border: 1px solid rgba(244, 63, 94, 0.44);
    border-radius: 14px;
}
QLabel[role="offlineTitle"] {
    font-size: 13.5px;
    font-weight: 800;
    color: #fda4af;
}
QLabel[role="offlineSub"] {
    font-size: 12px;
    color: #cbd5e1;
}

/* Modern Animated Loading Banner */
QFrame[card="loadingBanner"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(14, 165, 233, 0.14), stop:1 rgba(16, 185, 129, 0.08));
    border: 1px solid rgba(56, 189, 248, 0.36);
    border-radius: 13px;
}
QLabel[role="loadingTitle"] {
    font-size: 12.5px;
    font-weight: 700;
    color: #e0f2fe;
}
QLabel[role="loadingSub"] {
    font-size: 11.5px;
    color: #94a3b8;
}

/* Redesigned "Aktif di Layar TV" Showcase & 3-Column Action Dock */
QFrame[card="nowShowcase"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(15, 23, 42, 0.86), stop:1 rgba(11, 16, 26, 0.72));
    border: 1px solid rgba(148, 163, 184, 0.16);
    border-left: 3px solid #38bdf8;
    border-radius: 12px;
}
QFrame[card="nowShowcaseUi"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(16, 185, 129, 0.10), stop:0.65 rgba(11, 16, 26, 0.80));
    border: 1px solid rgba(16, 185, 129, 0.24);
    border-left: 3px solid #10b981;
    border-radius: 12px;
}
QFrame[card="nowShowcaseVideo"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(245, 158, 11, 0.11), stop:0.65 rgba(11, 16, 26, 0.80));
    border: 1px solid rgba(245, 158, 11, 0.26);
    border-left: 3px solid #f59e0b;
    border-radius: 12px;
}
QFrame[card="nowShowcaseOffline"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(244, 63, 94, 0.10), stop:0.65 rgba(11, 16, 26, 0.80));
    border: 1px solid rgba(244, 63, 94, 0.24);
    border-left: 3px solid #f43f5e;
    border-radius: 12px;
}
QLabel[role="nowPkgChip"] {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
    color: #93c5fd;
    background-color: rgba(15, 23, 42, 0.85);
    border: 1px solid rgba(56, 189, 248, 0.24);
    border-radius: 7px;
    padding: 2px 8px;
}
QFrame[card="nowNotice"] {
    background-color: rgba(245, 158, 11, 0.11);
    border: 1px solid rgba(245, 158, 11, 0.30);
    border-radius: 9px;
}
QLabel[role="nowNoticeTxt"] {
    font-size: 11.5px;
    color: #fcd34d;
}
QPushButton[dock="home"] {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(56, 189, 248, 0.18), stop:1 rgba(37, 99, 235, 0.10));
    border: 1px solid rgba(56, 189, 248, 0.36);
    border-radius: 9px;
    padding: 6px 8px;
    color: #e0f2fe;
    font-size: 11.5px;
    font-weight: 700;
}
QPushButton[dock="home"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(56, 189, 248, 0.28), stop:1 rgba(37, 99, 235, 0.18));
    border-color: rgba(125, 211, 252, 0.55);
}
QPushButton[dock="stop"] {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(244, 63, 94, 0.20), stop:1 rgba(190, 18, 60, 0.11));
    border: 1px solid rgba(244, 63, 94, 0.40);
    border-radius: 9px;
    padding: 6px 8px;
    color: #fecdd3;
    font-size: 11.5px;
    font-weight: 700;
}
QPushButton[dock="stop"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(244, 63, 94, 0.30), stop:1 rgba(190, 18, 60, 0.20));
}
QPushButton[dock="rec"] {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(20, 184, 166, 0.17), stop:1 rgba(15, 23, 42, 0.70));
    border: 1px solid rgba(45, 212, 191, 0.34);
    border-radius: 9px;
    padding: 6px 8px;
    color: #ccfbf1;
    font-size: 11.5px;
    font-weight: 700;
}
QPushButton[dock="rec"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(20, 184, 166, 0.28), stop:1 rgba(15, 23, 42, 0.80));
}
QPushButton[dock="recActive"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #e11d48, stop:1 #be123c);
    border: 1px solid rgba(251, 113, 133, 0.55);
    border-radius: 9px;
    padding: 6px 8px;
    color: #ffffff;
    font-size: 11.5px;
    font-weight: 700;
}
QPushButton[dock="home"]:disabled,
QPushButton[dock="stop"]:disabled,
QPushButton[dock="rec"]:disabled,
QPushButton[dock="recActive"]:disabled {
    background: #121926;
    color: #475569;
    border: 1px solid rgba(148, 163, 184, 0.10);
}
QFrame#NowRecentSep {
    border-top: 1px solid rgba(148, 163, 184, 0.14);
    background: transparent;
}
QFrame[card="batch"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(37, 99, 235, 0.20), stop:1 rgba(13, 148, 136, 0.16));
    border: 1px solid rgba(56, 189, 248, 0.36);
    border-radius: 13px;
}
QFrame[rowItem="true"] {
    background-color: rgba(15, 23, 42, 0.55);
    border: 1px solid rgba(148, 163, 184, 0.12);
    border-radius: 11px;
}
QFrame[rowItem="true"][activeRow="true"] {
    background-color: rgba(56, 189, 248, 0.09);
    border: 1px solid rgba(56, 189, 248, 0.32);
    border-left: 3px solid #38bdf8;
}

/* Typography */
QLabel[role="pageTitle"] {
    font-size: 17px;
    font-weight: 800;
    color: #f8fafc;
}
QLabel[role="pageSub"] {
    font-size: 11.5px;
    color: #7c8ca3;
}
QLabel[role="kicker"] {
    font-size: 10px;
    font-weight: 800;
    color: #64748b;
    letter-spacing: 0.7px;
}
QLabel[role="cardTitle"] {
    font-size: 13.5px;
    font-weight: 700;
    color: #f1f5f9;
}
QLabel[role="nowApp"] {
    font-size: 16.5px;
    font-weight: 800;
    color: #f8fafc;
}
QLabel[role="muted"] {
    font-size: 11.5px;
    color: #8293aa;
}
QLabel[role="monoChip"] {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11.5px;
    color: #cbd5e1;
    background-color: rgba(15, 23, 42, 0.78);
    border: 1px solid rgba(148, 163, 184, 0.22);
    border-radius: 7px;
    padding: 3px 9px;
}
QLabel[role="versionPill"] {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
    color: #93c5fd;
    background-color: rgba(15, 23, 42, 0.85);
    border: 1px solid rgba(59, 130, 246, 0.28);
    border-radius: 6px;
    padding: 2px 7px;
}
QLabel[role="kvKey"] {
    font-size: 11px;
    font-weight: 600;
    color: #64748b;
}
QLabel[role="kvVal"] {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 12.5px;
    font-weight: 600;
    color: #e2e8f0;
}

/* Badges */
QLabel[badge="online"] {
    background-color: rgba(16, 185, 129, 0.16);
    border: 1px solid rgba(16, 185, 129, 0.45);
    color: #34d399;
    border-radius: 11px;
    padding: 3px 11px;
    font-size: 11.5px;
    font-weight: 700;
}
QLabel[badge="offline"] {
    background-color: rgba(244, 63, 94, 0.15);
    border: 1px solid rgba(244, 63, 94, 0.40);
    color: #fb7185;
    border-radius: 11px;
    padding: 3px 11px;
    font-size: 11.5px;
    font-weight: 700;
}
QLabel[badge="checking"] {
    background-color: rgba(245, 158, 11, 0.15);
    border: 1px solid rgba(245, 158, 11, 0.40);
    color: #fbbf24;
    border-radius: 11px;
    padding: 3px 11px;
    font-size: 11.5px;
    font-weight: 700;
}
QLabel[badge="neutral"] {
    background-color: rgba(30, 41, 59, 0.85);
    border: 1px solid rgba(148, 163, 184, 0.22);
    color: #94a3b8;
    border-radius: 11px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
}
QLabel[badge="user"] {
    background-color: rgba(56, 189, 248, 0.14);
    border: 1px solid rgba(56, 189, 248, 0.34);
    color: #7dd3fc;
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 10.5px;
    font-weight: 700;
}
QLabel[badge="system"] {
    background-color: rgba(71, 85, 105, 0.25);
    border: 1px solid rgba(100, 116, 139, 0.30);
    color: #94a3b8;
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 10.5px;
    font-weight: 600;
}

/* Buttons */
QPushButton[btn="primary"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #2563eb, stop:1 #0284c7);
    color: #ffffff;
    font-weight: 700;
    font-size: 12.5px;
    border-radius: 10px;
    padding: 8px 15px;
    border: 1px solid rgba(125, 211, 252, 0.35);
}
QPushButton[btn="primary"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #3b82f6, stop:1 #0ea5e9);
}
QPushButton[btn="emerald"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #059669, stop:1 #0d9488);
    color: #ffffff;
    font-weight: 700;
    font-size: 12.5px;
    border-radius: 10px;
    padding: 8px 15px;
    border: 1px solid rgba(110, 231, 183, 0.32);
}
QPushButton[btn="emerald"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #10b981, stop:1 #14b8a6);
}
QPushButton[btn="secondary"] {
    background-color: #192232;
    color: #e2e8f0;
    font-weight: 600;
    font-size: 12.5px;
    border-radius: 9px;
    padding: 7px 12px;
    border: 1px solid rgba(148, 163, 184, 0.22);
}
QPushButton[btn="secondary"]:hover {
    background-color: #222e43;
    border-color: rgba(56, 189, 248, 0.40);
}
QPushButton[btn="danger"] {
    background-color: rgba(244, 63, 94, 0.14);
    color: #fda4af;
    font-weight: 600;
    font-size: 12.5px;
    border-radius: 9px;
    padding: 7px 12px;
    border: 1px solid rgba(244, 63, 94, 0.36);
}
QPushButton[btn="danger"]:hover {
    background-color: rgba(244, 63, 94, 0.26);
}
QPushButton[btn="dangerSolid"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #e11d48, stop:1 #be123c);
    color: #ffffff;
    font-weight: 700;
    font-size: 12.5px;
    border-radius: 10px;
    padding: 8px 15px;
    border: none;
}
QPushButton[btn="primary"]:disabled,
QPushButton[btn="emerald"]:disabled,
QPushButton[btn="secondary"]:disabled,
QPushButton[btn="danger"]:disabled,
QPushButton[btn="dangerSolid"]:disabled {
    background: #121926;
    color: #475569;
    border: 1px solid rgba(148, 163, 184, 0.10);
}

/* Segmented Buttons */
QPushButton[seg="true"] {
    background: transparent;
    border: none;
    border-radius: 7px;
    padding: 6px 13px;
    color: #8293aa;
    font-size: 12px;
    font-weight: 600;
}
QPushButton[seg="true"][active="true"] {
    background-color: #1c3557;
    color: #7dd3fc;
}

/* Control Center Tiles */
QPushButton[tile="normal"] {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #182132, stop:1 #141c2a);
    border: 1px solid rgba(148, 163, 184, 0.16);
    border-radius: 12px;
    padding: 0px;
}
QPushButton[tile="normal"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #1e2a3f, stop:1 #192336);
    border-color: rgba(56, 189, 248, 0.40);
}
QPushButton[tile="danger"] {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(244, 63, 94, 0.13), stop:1 rgba(190, 18, 60, 0.08));
    border: 1px solid rgba(244, 63, 94, 0.30);
    border-radius: 12px;
    padding: 0px;
}
QPushButton[tile="danger"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 rgba(244, 63, 94, 0.24), stop:1 rgba(190, 18, 60, 0.16));
    border-color: rgba(244, 63, 94, 0.55);
}
QPushButton[tile="normal"]:disabled,
QPushButton[tile="danger"]:disabled {
    background: #0f1520;
    border: 1px solid rgba(148, 163, 184, 0.08);
}

/* D-Pad */
QPushButton[dpad="dir"] {
    background-color: #192232;
    border: 1px solid rgba(148, 163, 184, 0.22);
    border-radius: 12px;
    font-size: 15px;
    font-weight: 700;
    min-width: 58px;
    min-height: 50px;
}
QPushButton[dpad="dir"]:hover {
    background-color: #233047;
    border-color: rgba(56, 189, 248, 0.45);
}
QPushButton[dpad="ok"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #2563eb, stop:1 #0284c7);
    border: 1px solid rgba(125, 211, 252, 0.38);
    border-radius: 14px;
    color: #ffffff;
    font-size: 14px;
    font-weight: 800;
    min-width: 62px;
    min-height: 54px;
}

/* Inputs */
QLineEdit, QComboBox, QSpinBox {
    background-color: #0b1019;
    border: 1px solid rgba(148, 163, 184, 0.22);
    border-radius: 9px;
    padding: 7px 10px;
    color: #f1f5f9;
    font-size: 12.5px;
}
QLineEdit:focus, QComboBox:focus, QSpinBox:focus {
    border-color: #38bdf8;
}
QComboBox::drop-down {
    border: none;
    width: 22px;
}
QComboBox QAbstractItemView {
    background-color: #111827;
    border: 1px solid rgba(56, 189, 248, 0.30);
    selection-background-color: #1e3a5f;
    color: #f1f5f9;
    outline: 0;
}

QPlainTextEdit {
    background-color: #070b11;
    border: 1px solid rgba(148, 163, 184, 0.14);
    border-radius: 10px;
    padding: 8px;
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11.5px;
    color: #94a3b8;
}

QProgressBar {
    background-color: #1a2333;
    border: none;
    border-radius: 5px;
    min-height: 9px;
    max-height: 9px;
    text-align: center;
}
QProgressBar::chunk {
    border-radius: 5px;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284c7, stop:0.6 #14b8a6, stop:1 #10b981);
}

QCheckBox {
    spacing: 8px;
    font-size: 12.5px;
    color: #cbd5e1;
}
QCheckBox::indicator {
    width: 17px;
    height: 17px;
    border-radius: 5px;
    border: 1px solid rgba(148, 163, 184, 0.40);
    background-color: #0b1019;
}
QCheckBox::indicator:checked {
    background-color: #0284c7;
    border-color: #38bdf8;
}

QLabel#ToastBanner {
    background-color: #152236;
    border: 1px solid rgba(56, 189, 248, 0.45);
    border-radius: 10px;
    color: #f8fafc;
    font-size: 12.5px;
    font-weight: 600;
    padding: 9px 16px;
}

/* v7.0 Modern Lock Hero, Billing KPIs, Update Banner & Sub-Panels */
QFrame[card="lockHeroOpen"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(16, 185, 129, 0.16), stop:0.55 #0f1726, stop:1 rgba(14, 165, 233, 0.12));
    border: 1px solid rgba(16, 185, 129, 0.36);
    border-radius: 16px;
}
QFrame[card="lockHeroLocked"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(244, 63, 94, 0.24), stop:0.55 #1c0e16, stop:1 rgba(245, 158, 11, 0.14));
    border: 1px solid rgba(244, 63, 94, 0.50);
    border-radius: 16px;
}
QFrame[card="subPanel"] {
    background-color: rgba(9, 14, 23, 0.78);
    border: 1px solid rgba(148, 163, 184, 0.16);
    border-radius: 12px;
}
QFrame[card="updateBanner"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(14, 165, 233, 0.22), stop:1 rgba(16, 185, 129, 0.18));
    border: 1px solid rgba(56, 189, 248, 0.45);
    border-radius: 12px;
}
QFrame[kpi="danger"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(244, 63, 94, 0.20), stop:1 #0f1624);
    border: 1px solid rgba(244, 63, 94, 0.40);
    border-radius: 14px;
}
QFrame[kpi="amber"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(245, 158, 11, 0.18), stop:1 #0f1624);
    border: 1px solid rgba(245, 158, 11, 0.38);
    border-radius: 14px;
}
QFrame[kpi="emerald"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(16, 185, 129, 0.18), stop:1 #0f1624);
    border: 1px solid rgba(16, 185, 129, 0.38);
    border-radius: 14px;
}
QFrame[kpi="sky"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(56, 189, 248, 0.18), stop:1 #0f1624);
    border: 1px solid rgba(56, 189, 248, 0.36);
    border-radius: 14px;
}
QLabel[role="kpiNum"] {
    font-size: 22px;
    font-weight: 800;
    color: #f8fafc;
}
QLabel[role="kpiSub"] {
    font-size: 11px;
    color: #94a3b8;
    font-weight: 600;
}
QLabel[role="timerBig"] {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 24px;
    font-weight: 800;
    color: #f8fafc;
    background-color: rgba(9, 14, 23, 0.85);
    border: 1px solid rgba(245, 158, 11, 0.30);
    border-radius: 11px;
    padding: 8px 12px;
}
QLabel[navBadge="danger"] {
    background-color: rgba(244, 63, 94, 0.25);
    border: 1px solid rgba(244, 63, 94, 0.55);
    color: #fda4af;
    border-radius: 9px;
    padding: 1px 6px;
    font-size: 10px;
    font-weight: 800;
}
QPushButton[modePill="true"] {
    background-color: rgba(15, 23, 42, 0.85);
    border: 1px solid rgba(148, 163, 184, 0.22);
    color: #94a3b8;
    border-radius: 9px;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 700;
}
QPushButton[modePill="true"]:hover {
    border-color: rgba(56, 189, 248, 0.45);
    color: #e2e8f0;
}
QPushButton[modePill="true"][active="true"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(37, 99, 235, 0.30), stop:1 rgba(2, 132, 199, 0.26));
    border-color: rgba(56, 189, 248, 0.65);
    color: #e0f2fe;
}

/* v7.2 Modern Top Bar Update Pill & Aesthetic Updates Page */
QPushButton[btn="updatePill"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0284c7, stop:1 #059669);
    color: #ffffff;
    font-weight: 700;
    font-size: 12px;
    border-radius: 15px;
    padding: 6px 14px;
    border: 1px solid rgba(110, 231, 183, 0.48);
}
QPushButton[btn="updatePill"]:hover {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #0ea5e9, stop:1 #10b981);
}
QPushButton[btn="headerRefresh"] {
    background-color: rgba(25, 34, 50, 0.92);
    color: #e2e8f0;
    font-weight: 600;
    font-size: 12px;
    border-radius: 15px;
    padding: 6px 14px;
    border: 1px solid rgba(148, 163, 184, 0.26);
}
QPushButton[btn="headerRefresh"]:hover {
    background-color: #233047;
    border-color: rgba(56, 189, 248, 0.45);
    color: #ffffff;
}
QFrame[card="updateHeroLatest"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(16, 185, 129, 0.18), stop:0.55 #0f1726, stop:1 rgba(14, 165, 233, 0.13));
    border: 1px solid rgba(16, 185, 129, 0.38);
    border-radius: 16px;
}
QFrame[card="updateHeroAvail"] {
    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 rgba(14, 165, 233, 0.26), stop:0.55 #0f1726, stop:1 rgba(16, 185, 129, 0.20));
    border: 1px solid rgba(56, 189, 248, 0.54);
    border-radius: 16px;
}
QFrame[card="releaseItem"] {
    background-color: rgba(15, 23, 38, 0.78);
    border: 1px solid rgba(148, 163, 184, 0.14);
    border-radius: 11px;
}
QLabel[role="releaseTitle"] {
    font-size: 13px;
    font-weight: 700;
    color: #f1f5f9;
}
QLabel[role="releaseDesc"] {
    font-size: 12px;
    color: #94a3b8;
}
QLabel[chip="uptime"] {
    font-family: "Cascadia Mono", "Consolas", monospace;
    font-size: 11px;
    font-weight: 700;
    color: #6ee7b7;
    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 rgba(16, 185, 129, 0.24), stop:1 rgba(14, 165, 233, 0.18));
    border: 1px solid rgba(52, 211, 153, 0.50);
    border-radius: 10px;
    padding: 3px 10px;
}
QLabel[apkCmp="update"] {
    background-color: rgba(16, 185, 129, 0.20);
    border: 1px solid rgba(52, 211, 153, 0.52);
    color: #34d399;
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}
QLabel[apkCmp="same"] {
    background-color: rgba(56, 189, 248, 0.18);
    border: 1px solid rgba(56, 189, 248, 0.48);
    color: #7dd3fc;
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}
QLabel[apkCmp="warn"] {
    background-color: rgba(244, 63, 94, 0.20);
    border: 1px solid rgba(251, 113, 133, 0.54);
    color: #fda4af;
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}
QLabel[apkCmp="new"] {
    background-color: rgba(168, 85, 247, 0.20);
    border: 1px solid rgba(192, 132, 252, 0.50);
    color: #d8b4fe;
    border-radius: 9px;
    padding: 2px 8px;
    font-size: 11px;
    font-weight: 700;
}

/* ---------- Traktir Kopi QRIS Support Popup ---------- */
QDialog#SupportDialog {
    background-color: #0b1120;
}
QFrame#SupportCard {
    background-color: #10192b;
    border: 1px solid rgba(56, 189, 248, 0.28);
    border-radius: 18px;
}
QLabel#SupportGratisPill {
    background-color: rgba(16, 185, 129, 0.16);
    border: 1px solid rgba(52, 211, 153, 0.45);
    color: #34d399;
    border-radius: 11px;
    padding: 4px 11px;
    font-size: 11px;
    font-weight: 800;
}
QLabel#SupportTitle {
    font-size: 20px;
    font-weight: 800;
    color: #f8fafc;
}
QLabel#SupportBody {
    font-size: 12.5px;
    color: #cbd5e1;
}
QLabel#SupportNote {
    background-color: rgba(56, 189, 248, 0.09);
    border: 1px solid rgba(56, 189, 248, 0.24);
    border-radius: 10px;
    padding: 8px 11px;
    color: #93c5fd;
    font-size: 11.5px;
}
QFrame#SupportQrisFrame {
    background-color: #ffffff;
    border-radius: 14px;
    border: 2px solid rgba(148, 163, 184, 0.25);
}

/* ---------- Wallpaper Studio Page ---------- */
QFrame#WpBezel {
    background-color: #060a12;
    border: 2px solid rgba(56, 189, 248, 0.28);
    border-radius: 14px;
}
QFrame[card="wpPreset"] {
    background-color: rgba(15, 23, 42, 0.90);
    border: 1px solid rgba(148, 163, 184, 0.18);
    border-radius: 13px;
}
QFrame[card="wpPreset"]:hover {
    border-color: rgba(56, 189, 248, 0.55);
    background-color: rgba(20, 32, 56, 0.96);
}
QLabel#WpSafeNote {
    background-color: rgba(16, 185, 129, 0.10);
    border: 1px solid rgba(52, 211, 153, 0.30);
    border-radius: 10px;
    padding: 8px 11px;
    color: #6ee7b7;
    font-size: 11.5px;
}

/* ---------- Modern Scrcpy Launch Loading Overlay ---------- */
QFrame#ScrcpyLaunchBackdrop {
    background-color: rgba(4, 8, 16, 188);
}
QFrame#ScrcpyLaunchCard {
    background-color: #0f172a;
    border: 1px solid rgba(56, 189, 248, 0.45);
    border-radius: 18px;
}
QLabel#ScrcpyLaunchTitle {
    font-size: 16px;
    font-weight: 800;
    color: #f8fafc;
}
QLabel#ScrcpyLaunchStage {
    font-size: 12.5px;
    font-weight: 700;
    color: #38bdf8;
}
QLabel#ScrcpyLaunchSub {
    font-size: 11.5px;
    color: #94a3b8;
}
QLabel#ScrcpyLaunchPlan {
    background-color: rgba(56, 189, 248, 0.14);
    border: 1px solid rgba(56, 189, 248, 0.32);
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 700;
    color: #7dd3fc;
}
QLabel#ScrcpyLaunchTimer {
    font-size: 11.5px;
    font-weight: 700;
    color: #6ee7b7;
}
QPushButton[btn="amberFix"] {
    background-color: #f59e0b;
    color: #0b1120;
    border: none;
    border-radius: 8px;
    padding: 4px 10px;
    font-size: 11.5px;
    font-weight: 800;
}
QPushButton[btn="amberFix"]:hover {
    background-color: #fbbf24;
}
"""
