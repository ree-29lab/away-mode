#!/usr/bin/env python3
"""预启动 —— 一个不常驻的窗口程序。壳在外面，活还是 bin/预启动 干的。

为什么是壳：上膛 / 收工 / 体检的全部判断都在那份 bash 里，多一个窗口不该出现第二套逻辑。
这里只做三件事：读 `预启动 json`、把状态画出来、把按钮接到 `预启动 on/off`。

为什么用 PyObjC 而不是 Swift：这台机器上 CommandLineTools 里有两个重复的
`SwiftBridging` modulemap（2023 年的遗留 module.modulemap 和 2025 年的 bridging.modulemap），
`import Foundation` 直接编译不过，删那个文件要 root。PyObjC 不需要编译，且系统里已有。

界面为什么长这样：这是一个"给机器上膛"的开关，不是数据面板。所以主视觉是一圈倒数环
（窗口还剩多少一眼看得出来），下面才是八条体检。深色是刻意的——它常在出门前匆匆扫一眼，
深底 + 薄荷绿的高对比比跟随系统浅色更容易一秒读懂状态。
"""

import json
import os
import re
import subprocess
import sys
import threading
import time

import AppKit
import objc
from PyObjCTools import AppHelper

ANSI = re.compile(r"\x1b\[[0-9;]*m")

PAD = 24
W = 560
H = 788

HERO_H = 208
CARD_H = 280
URL_H = 56
ROW_PITCH = 21
MAX_ROWS = 12


def strip_ansi(text):
    return ANSI.sub("", text)


def srgb(r, g, b, a=1.0):
    return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, a)


ACCENT = srgb(0.16, 0.90, 0.61)
WARN = AppKit.NSColor.systemOrangeColor()
BAD = AppKit.NSColor.systemRedColor()
DIM = srgb(1.0, 1.0, 1.0, 0.46)
DIM2 = srgb(1.0, 1.0, 1.0, 0.30)
INK = srgb(0.94, 0.96, 1.0)


def sf_symbol(name, size=13.0):
    """取一个 SF Symbol 的原图（模板图，颜色交给 NSImageView 的 tint）。"""
    img = AppKit.NSImage.imageWithSystemSymbolName_accessibilityDescription_(name, None)
    if img is None:
        return None
    cfg = AppKit.NSImageSymbolConfiguration.configurationWithPointSize_weight_(size, 0.0)
    return img.imageWithSymbolConfiguration_(cfg)


# ---------------------------------------------------------------- 找 bash 主程序


def locate_script():
    """顺序：环境变量 → 从本文件往上找 bin/预启动 → 默认项目路径。"""
    env = os.environ.get("AWAY_SCRIPT", "")
    if env and os.access(env, os.X_OK):
        return env

    here = os.path.dirname(os.path.abspath(__file__))
    probe = here
    for _ in range(6):
        candidate = os.path.join(probe, "bin", "预启动")
        if os.access(candidate, os.X_OK):
            return candidate
        parent = os.path.dirname(probe)
        if probe == parent:
            break
        probe = parent

    return None


SCRIPT = locate_script()


def run_script(args, callback):
    """在后台线程跑 bash，跑完回到主线程调 callback(返回码, 输出)。"""
    if not SCRIPT:
        AppHelper.callAfter(callback, -1, "找不到 bin/预启动（设 AWAY_SCRIPT 指过去）")
        return

    def worker():
        try:
            proc = subprocess.run(
                ["/bin/bash", SCRIPT] + args,
                stdin=subprocess.DEVNULL,      # 关键：没有 tty → 脚本会弹系统原生密码框
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                timeout=180,
                env={**os.environ, "TERM": "dumb"},
            )
            AppHelper.callAfter(callback, proc.returncode, proc.stdout or "")
        except subprocess.TimeoutExpired:
            AppHelper.callAfter(callback, -1, "超时：脚本 3 分钟没跑完")
        except Exception as exc:                # noqa: BLE001 —— 界面不能因为异常消失
            AppHelper.callAfter(callback, -1, f"{type(exc).__name__}: {exc}")

    threading.Thread(target=worker, daemon=True).start()


def human_duration(seconds):
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} 小时 {minutes} 分"
    if minutes:
        return f"{minutes} 分 {secs} 秒"
    return f"{secs} 秒"


def clock(seconds):
    """倒数环里的读数：小于 1 小时给 mm:ss，否则 h:mm:ss。"""
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


# 截图/演示用：真机地址不写进代码，也不写进截图
DEMO_URL = os.environ.get("AWAY_DEMO_URL") or "http://100.64.0.7:3081/"


def pretty_path(path):
    """底栏那条路径的显示方式：项目内的就显示相对路径，别把家目录和主机名印在截图里。"""
    if not path:
        return ""
    root = os.path.dirname(os.path.dirname(os.path.abspath(path)))
    if path.startswith(root + os.sep):
        return path[len(root) + 1:]
    home = os.path.expanduser("~")
    return path.replace(home, "~", 1) if path.startswith(home) else path


def fmt_stamp(epoch):
    if not epoch or epoch <= 0:
        return "—"
    return time.strftime("%m-%d %H:%M", time.localtime(epoch))


# ---------------------------------------------------------------- 画块


class BackdropView(AppKit.NSView):
    """整窗底色：上面深蓝灰、下面近黑，加一条极淡的顶光。"""

    def drawRect_(self, rect):
        bounds = self.bounds()
        AppKit.NSGradient.alloc().initWithStartingColor_endingColor_(
            srgb(0.004, 0.008, 0.015), srgb(0.062, 0.086, 0.125)
        ).drawInRect_angle_(bounds, 90)


class PanelView(AppKit.NSView):
    """一块圆角面板。fill/stroke 由子类或外部改属性后 setNeedsDisplay 触发。"""

    def initWithFrame_radius_(self, frame, radius):
        self = objc.super(PanelView, self).initWithFrame_(frame)
        if self is None:
            return None
        self.radius = radius
        self.fill_color = srgb(1.0, 1.0, 1.0, 0.045)
        self.stroke_color = srgb(1.0, 1.0, 1.0, 0.085)
        return self

    def drawRect_(self, rect):
        bounds = self.bounds()
        path = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            bounds, self.radius, self.radius
        )
        self.fill_color.set()
        path.fill()
        self.stroke_color.set()
        path.setLineWidth_(1.0)
        path.stroke()


class FlatButton(AppKit.NSButton):
    """自绘按钮。

    为什么不用原生 bezel：新版 macOS 的原生推按钮不吃 setBezelColor_，
    "上膛"这个主按钮就永远是灰的——主次全没了。自己画一个圆角块反而稳，
    而且不受系统主题影响（这窗口本来就是固定深色）。
    """

    def initFlatWithFrame_title_fill_textColor_(self, frame, title, fill, text_color):
        self = objc.super(FlatButton, self).initWithFrame_(frame)
        if self is None:
            return None
        self.fill_color = fill
        self.text_color = text_color
        self.radius = 9.0
        self.border_color = None
        self._pressed = False
        self.setBordered_(False)
        self.setTitle_(title)
        return self

    def setFillColor_(self, color):
        self.fill_color = color
        self.setNeedsDisplay_(True)

    @objc.python_method
    def set_border(self, color):
        self.border_color = color
        self.setNeedsDisplay_(True)

    def highlight_(self, flag):
        self._pressed = bool(flag)
        self.setNeedsDisplay_(True)

    def drawRect_(self, rect):
        bounds = self.bounds()
        path = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
            bounds, self.radius, self.radius
        )
        fill = self.fill_color
        if not self.isEnabled():
            fill = fill.colorWithAlphaComponent_(fill.alphaComponent() * 0.35)
        elif self._pressed:
            fill = fill.blendedColorWithFraction_ofColor_(0.18, srgb(0.0, 0.0, 0.0))
        fill.set()
        path.fill()
        if self.border_color is not None:
            self.border_color.set()
            path.setLineWidth_(1.0)
            path.stroke()

        color = self.text_color
        if not self.isEnabled():
            color = color.colorWithAlphaComponent_(0.4)

        style = AppKit.NSMutableParagraphStyle.alloc().init()
        style.setAlignment_(AppKit.NSTextAlignmentCenter)
        if self.image() is not None and not self.title():
            image = self.image()
            size = image.size()
            image.drawInRect_(
                AppKit.NSMakeRect(
                    (bounds.size.width - size.width) / 2.0,
                    (bounds.size.height - size.height) / 2.0,
                    size.width,
                    size.height,
                )
            )
            return
        rect = AppKit.NSMakeRect(
            bounds.origin.x, (bounds.size.height - 18.0) / 2.0, bounds.size.width, 18.0
        )
        AppKit.NSString.stringWithString_(self.title()).drawInRect_withAttributes_(
            rect,
            {
                AppKit.NSFontAttributeName: AppKit.NSFont.systemFontOfSize_weight_(
                    13.0, AppKit.NSFontWeightMedium
                ),
                AppKit.NSForegroundColorAttributeName: color,
                AppKit.NSParagraphStyleAttributeName: style,
            },
        )


class HeroView(PanelView):
    """主面板：左边一圈倒数环，右边三行字。未上膛时环是暗的、读数写「待命」。"""

    def initWithFrame_(self, frame):
        self = objc.super(HeroView, self).initWithFrame_radius_(frame, 18.0)
        if self is None:
            return None
        self.progress = None          # None = 未上膛
        self.readout = "待命"
        self.readout_hint = "机器按正常规则睡眠"
        self.readout_color = DIM
        return self

    def set_state(self, progress, readout, hint, color):
        self.stroke_color = color.colorWithAlphaComponent_(0.20) if progress is not None else srgb(1.0, 1.0, 1.0, 0.085)
        self.progress = progress
        self.readout = readout
        self.readout_hint = hint
        self.readout_color = color
        self.setNeedsDisplay_(True)

    def drawRect_(self, rect):
        objc.super(HeroView, self).drawRect_(rect)
        bounds = self.bounds()
        cx = bounds.origin.x + 112.0
        cy = bounds.origin.y + bounds.size.height / 2.0
        radius = 66.0
        lw = 10.0

        # 轨：一整圈暗环，代表"一整个窗口"
        track = AppKit.NSBezierPath.bezierPath()
        track.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_(
            AppKit.NSMakePoint(cx, cy), radius, 0.0, 360.0
        )
        track.setLineWidth_(lw)
        srgb(1.0, 1.0, 1.0, 0.075).set()
        track.stroke()

        if self.progress is not None:
            sweep = max(0.004, min(1.0, float(self.progress))) * 360.0
            arc = AppKit.NSBezierPath.bezierPath()
            arc.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_clockwise_(
                AppKit.NSMakePoint(cx, cy), radius, 90.0, 90.0 - sweep, True
            )
            arc.setLineWidth_(lw)
            arc.setLineCapStyle_(1)  # 圆头
            AppKit.NSGraphicsContext.saveGraphicsState()
            glow = AppKit.NSShadow.alloc().init()
            glow.setShadowColor_(self.readout_color.colorWithAlphaComponent_(0.55))
            glow.setShadowBlurRadius_(9.0)
            glow.setShadowOffset_(AppKit.NSMakeSize(0.0, 0.0))
            glow.set()
            self.readout_color.set()
            arc.stroke()
            AppKit.NSGraphicsContext.restoreGraphicsState()

        # 环内的读数
        big = AppKit.NSFont.monospacedDigitSystemFontOfSize_weight_(21.0, 0.35)
        small = AppKit.NSFont.systemFontOfSize_(9.0)
        big_style = AppKit.NSMutableParagraphStyle.alloc().init()
        big_style.setAlignment_(AppKit.NSTextAlignmentCenter)
        AppKit.NSString.stringWithString_(self.readout).drawInRect_withAttributes_(
            AppKit.NSMakeRect(cx - radius, cy + 1.0, radius * 2.0, 26.0),
            {
                AppKit.NSFontAttributeName: big,
                AppKit.NSForegroundColorAttributeName: self.readout_color,
                AppKit.NSParagraphStyleAttributeName: big_style,
            },
        )
        AppKit.NSString.stringWithString_(self.readout_hint).drawInRect_withAttributes_(
            AppKit.NSMakeRect(cx - radius - 12.0, cy - 18.0, radius * 2.0 + 24.0, 14.0),
            {
                AppKit.NSFontAttributeName: small,
                AppKit.NSForegroundColorAttributeName: DIM2,
                AppKit.NSParagraphStyleAttributeName: big_style,
            },
        )

        # 右边文字的竖直分隔线
        divider = AppKit.NSBezierPath.bezierPath()
        divider.moveToPoint_(AppKit.NSMakePoint(bounds.origin.x + 196.0, bounds.origin.y + 30.0))
        divider.lineToPoint_(
            AppKit.NSMakePoint(bounds.origin.x + 196.0, bounds.origin.y + bounds.size.height - 30.0)
        )
        divider.setLineWidth_(1.0)
        srgb(1.0, 1.0, 1.0, 0.07).set()
        divider.stroke()


# ---------------------------------------------------------------- 控制器


class Controller(AppKit.NSObject):
    def init(self):
        self = objc.super(Controller, self).init()
        self.window = None
        self.hero = None
        self.state_label = None
        self.detail_a = None
        self.detail_b = None
        self.duration_popup = None
        self.arm_button = None
        self.off_button = None
        self.off_sleep_button = None
        self.refresh_button = None
        self.row_views = []
        self.url_field = None
        self.log_field = None
        self.footer = None
        self.spinner = None
        self.updated = None
        self.state = None
        self.fetched_at = time.time()
        self.busy = False
        self._timers = []
        return self

    # ---------------- 搭界面

    @objc.python_method          # 纯 Python 帮手：不让 PyObjC 去猜它的 Objective-C 签名
    def _label(self, text, size, bold=False, color=None, mono=False, weight=None):
        field = AppKit.NSTextField.labelWithString_(text)
        if mono:
            font = AppKit.NSFont.monospacedSystemFontOfSize_weight_(size, weight or 0.0)
        elif weight:
            font = AppKit.NSFont.systemFontOfSize_weight_(size, weight)
        elif bold:
            font = AppKit.NSFont.boldSystemFontOfSize_(size)
        else:
            font = AppKit.NSFont.systemFontOfSize_(size)
        field.setFont_(font)
        field.setTextColor_(color if color is not None else INK)
        return field

    def build(self, width=W, height=H):
        mask = (
            AppKit.NSTitledWindowMask
            | AppKit.NSClosableWindowMask
            | AppKit.NSMiniaturizableWindowMask
            | getattr(AppKit, "NSFullSizeContentViewWindowMask", 1 << 15)
        )
        self.window = AppKit.NSWindow.alloc().initWithContentRect_styleMask_backing_defer_(
            AppKit.NSMakeRect(0, 0, width, height), mask, AppKit.NSBackingStoreBuffered, False
        )
        self.window.setTitle_("预启动")
        self.window.setReleasedWhenClosed_(False)
        self.window.setAppearance_(
            AppKit.NSAppearance.appearanceNamed_(AppKit.NSAppearanceNameDarkAqua)
        )
        self.window.setTitlebarAppearsTransparent_(True)
        self.window.setTitleVisibility_(1)          # 标题栏留白，只留红绿灯
        self.window.setMovableByWindowBackground_(True)
        self.window.setBackgroundColor_(srgb(0.02, 0.03, 0.05))
        self.window.center()

        backdrop = BackdropView.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, width, height))
        self.window.setContentView_(backdrop)
        view = backdrop

        y = height - 52.0                            # 红绿灯下沿

        # ---- 顶栏：图标 + 名字 + 一行小字
        icon = self._app_icon()
        if icon is not None:
            image_view = AppKit.NSImageView.alloc().initWithFrame_(
                AppKit.NSMakeRect(PAD, y - 44.0, 42.0, 42.0)
            )
            image_view.setImage_(icon)
            view.addSubview_(image_view)

        title = self._label("预启动", 21.0, weight=AppKit.NSFontWeightSemibold)
        title.setFrame_(AppKit.NSMakeRect(PAD + 54.0, y - 27.0, 260.0, 26.0))
        view.addSubview_(title)

        tagline = self._label("AWAY MODE · 限时可用窗口", 9.5, color=DIM2, weight=AppKit.NSFontWeightMedium)
        tagline.setFrame_(AppKit.NSMakeRect(PAD + 55.0, y - 43.0, 320.0, 14.0))
        view.addSubview_(tagline)

        self.updated = self._label("", 10.0, color=DIM2)
        self.updated.setAlignment_(AppKit.NSTextAlignmentRight)
        self.updated.setFrame_(AppKit.NSMakeRect(width - PAD - 220.0, y - 26.0, 220.0, 14.0))
        view.addSubview_(self.updated)

        y -= 56.0
        y -= 16.0

        # ---- 主面板
        hero_frame = AppKit.NSMakeRect(PAD, y - HERO_H, width - 2 * PAD, HERO_H)
        self.hero = HeroView.alloc().initWithFrame_(hero_frame)
        view.addSubview_(self.hero)

        self.state_label = self._label("正在读取状态…", 23.0, weight=AppKit.NSFontWeightSemibold)
        self.state_label.setFrame_(AppKit.NSMakeRect(208.0, HERO_H - 76.0, width - 2 * PAD - 232.0, 30.0))
        self.hero.addSubview_(self.state_label)

        self.detail_a = self._label("", 12.0, color=DIM)
        self.detail_a.setFrame_(AppKit.NSMakeRect(208.0, HERO_H - 102.0, width - 2 * PAD - 232.0, 18.0))
        self.hero.addSubview_(self.detail_a)

        self.detail_b = self._label("", 12.0, color=DIM)
        self.detail_b.setFrame_(AppKit.NSMakeRect(208.0, HERO_H - 124.0, width - 2 * PAD - 232.0, 18.0))
        self.hero.addSubview_(self.detail_b)

        y -= HERO_H
        y -= 14.0

        # ---- 动作行
        self.duration_popup = AppKit.NSPopUpButton.alloc().initWithFrame_pullsDown_(
            AppKit.NSMakeRect(PAD, y - 32.0, 118.0, 32.0), False
        )
        self.duration_popup.addItemsWithTitles_(
            ["30 分钟", "1 小时", "2 小时", "4 小时", "8 小时", "自定义…"]
        )
        self.duration_popup.selectItemAtIndex_(3)
        view.addSubview_(self.duration_popup)

        self.arm_button = FlatButton.alloc().initFlatWithFrame_title_fill_textColor_(
            AppKit.NSMakeRect(PAD + 126.0, y - 32.0, 100.0, 32.0),
            "上膛",
            ACCENT,
            srgb(0.01, 0.06, 0.04),
        )
        self.arm_button.setTarget_(self)
        self.arm_button.setAction_("armTapped:")
        self.arm_button.setKeyEquivalent_("\r")
        view.addSubview_(self.arm_button)

        self.off_button = FlatButton.alloc().initFlatWithFrame_title_fill_textColor_(
            AppKit.NSMakeRect(PAD + 238.0, y - 32.0, 106.0, 32.0),
            "收工",
            srgb(1.0, 1.0, 1.0, 0.085),
            INK,
        )
        self.off_button.set_border(srgb(1.0, 1.0, 1.0, 0.12))
        self.off_button.setTarget_(self)
        self.off_button.setAction_("offTapped:")
        self.off_button.setToolTip_("只放开睡眠，不主动睡（人还在机器前时用这个）")
        view.addSubview_(self.off_button)

        # 收工并睡：和"到期自动销毁"完全同一个动作（熄屏 → 上锁 → 强制睡眠）。
        # 原来只有一颗「收工」，它不睡 —— 用户点了以为会像合盖一样睡下去，结果没有。
        self.off_sleep_button = FlatButton.alloc().initFlatWithFrame_title_fill_textColor_(
            AppKit.NSMakeRect(PAD + 352.0, y - 32.0, 118.0, 32.0),
            "收工并睡",
            srgb(1.0, 1.0, 1.0, 0.085),
            INK,
        )
        self.off_sleep_button.set_border(srgb(0.16, 0.90, 0.61, 0.35))
        self.off_sleep_button.setTarget_(self)
        self.off_sleep_button.setAction_("offSleepTapped:")
        self.off_sleep_button.setToolTip_("放开睡眠、熄屏上锁并立刻睡下去（等同合盖）")
        view.addSubview_(self.off_sleep_button)

        self.refresh_button = FlatButton.alloc().initFlatWithFrame_title_fill_textColor_(
            AppKit.NSMakeRect(width - PAD - 34.0, y - 32.0, 34.0, 32.0),
            "",
            srgb(1.0, 1.0, 1.0, 0.07),
            INK,
        )
        self.refresh_button.setImage_(sf_symbol("arrow.clockwise", 12.0))
        self.refresh_button.setTarget_(self)
        self.refresh_button.setAction_("refreshTapped:")
        self.refresh_button.setToolTip_("刷新")
        view.addSubview_(self.refresh_button)

        self.spinner = AppKit.NSProgressIndicator.alloc().initWithFrame_(
            AppKit.NSMakeRect(width - PAD - 62.0, y - 24.0, 16.0, 16.0)
        )
        self.spinner.setStyle_(AppKit.NSProgressIndicatorStyleSpinning)
        self.spinner.setControlSize_(AppKit.NSControlSizeSmall)
        self.spinner.setDisplayedWhenStopped_(False)
        view.addSubview_(self.spinner)

        y -= 32.0
        y -= 20.0

        # ---- 体检面板
        card = PanelView.alloc().initWithFrame_radius_(
            AppKit.NSMakeRect(PAD, y - CARD_H, width - 2 * PAD, CARD_H), 16.0
        )
        view.addSubview_(card)

        head = self._label("体 检", 10.0, color=DIM2, weight=AppKit.NSFontWeightSemibold)
        head.setFrame_(AppKit.NSMakeRect(18.0, CARD_H - 28.0, 200.0, 14.0))
        card.addSubview_(head)

        for i in range(MAX_ROWS):
            row_y = CARD_H - 52.0 - i * ROW_PITCH
            glyph = AppKit.NSImageView.alloc().initWithFrame_(
                AppKit.NSMakeRect(18.0, row_y, 14.0, 14.0)
            )
            glyph.setImageScaling_(AppKit.NSImageScaleProportionallyUpOrDown)
            card.addSubview_(glyph)
            text = self._label("", 11.5)
            text.setFrame_(AppKit.NSMakeRect(40.0, row_y - 1.0, width - 2 * PAD - 58.0, 16.0))
            card.addSubview_(text)
            glyph.setHidden_(True)
            text.setHidden_(True)
            self.row_views.append((glyph, text))

        y -= CARD_H
        y -= 14.0

        # ---- 手机该连
        url_card = PanelView.alloc().initWithFrame_radius_(
            AppKit.NSMakeRect(PAD, y - URL_H, width - 2 * PAD, URL_H), 14.0
        )
        url_card.fill_color = srgb(1.0, 1.0, 1.0, 0.03)
        view.addSubview_(url_card)

        url_head = self._label("手机该连", 10.0, color=DIM2, weight=AppKit.NSFontWeightSemibold)
        url_head.setFrame_(AppKit.NSMakeRect(18.0, URL_H - 26.0, 120.0, 13.0))
        url_card.addSubview_(url_head)

        self.url_field = self._label("", 12.5, mono=True, color=ACCENT, weight=0.0)
        self.url_field.setFrame_(AppKit.NSMakeRect(18.0, 12.0, width - 2 * PAD - 108.0, 20.0))
        self.url_field.setLineBreakMode_(AppKit.NSLineBreakByTruncatingMiddle)
        url_card.addSubview_(self.url_field)

        copy_btn = FlatButton.alloc().initFlatWithFrame_title_fill_textColor_(
            AppKit.NSMakeRect(width - 2 * PAD - 80.0, 11.0, 64.0, 26.0),
            "复制",
            srgb(1.0, 1.0, 1.0, 0.085),
            INK,
        )
        copy_btn.radius = 8.0
        copy_btn.set_border(srgb(1.0, 1.0, 1.0, 0.12))
        copy_btn.setTarget_(self)
        copy_btn.setAction_("copyTapped:")
        url_card.addSubview_(copy_btn)

        y -= URL_H
        y -= 12.0

        self.log_field = self._label("", 10.0, color=DIM2, mono=True)
        self.log_field.setFrame_(AppKit.NSMakeRect(PAD, y - 14.0, width - 2 * PAD, 14.0))
        self.log_field.setLineBreakMode_(AppKit.NSLineBreakByTruncatingTail)
        view.addSubview_(self.log_field)

        self.footer = self._label("", 9.0, color=srgb(1.0, 1.0, 1.0, 0.20))
        self.footer.setAlignment_(AppKit.NSTextAlignmentRight)
        self.footer.setFrame_(AppKit.NSMakeRect(PAD, y - 14.0, width - 2 * PAD, 14.0))
        view.addSubview_(self.footer)

        self.window.makeKeyAndOrderFront_(None)

    def _app_icon(self):
        """图标从 bundle 里读；源码目录里跑时退回到 app/预启动.icns。"""
        here = os.path.dirname(os.path.abspath(__file__))
        for candidate in (
            os.path.join(here, "预启动.icns"),
            os.path.join(here, "..", "Resources", "预启动.icns"),
            os.path.join(here, "..", "..", "Resources", "预启动.icns"),
        ):
            if os.path.exists(candidate):
                return AppKit.NSImage.alloc().initWithContentsOfFile_(candidate)
        return None

    def start_timers(self):
        self._timers.append(
            AppKit.NSTimer.scheduledTimerWithTimeInterval_repeats_block_(1.0, True, lambda _t: self.tick())
        )
        self._timers.append(
            AppKit.NSTimer.scheduledTimerWithTimeInterval_repeats_block_(5.0, True, lambda _t: self.auto_reload())
        )

    # ---------------- 读状态

    def reload(self):
        if not SCRIPT:
            self.state_label.setStringValue_("找不到 bin/预启动")
            self.state_label.setTextColor_(BAD)
            self.detail_a.setStringValue_("把它和 bin/预启动 放在同一个项目目录里，或设 AWAY_SCRIPT 指过去")
            return
        run_script(["json"], self._after_reload)

    def _after_reload(self, code, output):
        if code != 0:
            self.state_label.setStringValue_("读不到状态")
            self.state_label.setTextColor_(BAD)
            self.detail_a.setStringValue_(strip_ansi(output).strip()[:180])
            return
        try:
            self.state = json.loads(output)
        except json.JSONDecodeError as exc:
            self.state_label.setStringValue_("状态解析失败")
            self.detail_a.setStringValue_(str(exc))
            return
        self.fetched_at = time.time()
        self.render()

    def auto_reload(self):
        if not self.busy:
            self.reload()

    def _remaining(self):
        """读数统一从这里出：刷新时给的值 + 之后每秒自己减。"""
        if not self.state or not self.state.get("armed"):
            return 0
        return self.state.get("remainingSeconds", 0) - int(time.time() - self.fetched_at)

    def tick(self):
        if not self.state or not self.state.get("armed"):
            return
        left = self._remaining()
        tt_l = self.state.get("ttlSeconds") or 1
        if left > 0:
            self.hero.set_state(left / float(tt_l), clock(left), "剩余", WARN if left < 600 else ACCENT)
            self.state_label.setStringValue_("上膛中")
            self.state_label.setTextColor_(WARN if left < 600 else ACCENT)
            if left < 600:
                self.detail_a.setStringValue_(f"还剩 {human_duration(left)} —— 快到期了，可在手机上 renew")
        else:
            self.hero.set_state(None, "过期", "等守护收工", WARN)
            self.state_label.setStringValue_("已到期 · 等守护收工")
            self.state_label.setTextColor_(WARN)

    # ---------------- 画状态

    def render(self):
        state = self.state
        if state is None:
            return

        armed = state["armed"]
        left = state.get("remainingSeconds", 0)
        ttl = state.get("ttlSeconds") or 0
        color = (WARN if left < 600 else ACCENT) if left > 0 else WARN

        if armed:
            self.state_label.setStringValue_("上膛中" if left > 0 else "已到期 · 等守护收工")
            self.state_label.setTextColor_(color)
            self.hero.set_state(
                (left / float(ttl or 1)) if left > 0 else None,
                clock(left) if left > 0 else "过期",
                "剩余" if left > 0 else "等守护收工",
                color,
            )
            self.detail_a.setStringValue_(
                f"到期 {fmt_stamp(state['expiresAt'])} · 窗口 {ttl // 60} 分钟"
            )
            self.detail_b.setStringValue_(
                ("最近使用 " + fmt_stamp(state["lastSeenAt"])) if state.get("lastSeenAt") else "窗口内还没人连过"
            )
        else:
            self.state_label.setStringValue_("未上膛")
            self.state_label.setTextColor_(DIM)
            self.hero.set_state(None, "待命", "机器按正常规则睡眠", DIM)
            self.detail_a.setStringValue_("合盖就睡，外面连不进来 —— 上膛后才醒着")
            self.detail_b.setStringValue_(f"默认窗口 {ttl // 60} 分钟，可用上面自己改")

        self.updated.setStringValue_("更新于 " + time.strftime("%H:%M:%S"))
        self._render_rows(state)
        self._render_url(state)

        self.arm_button.setEnabled_(not self.busy)
        can_off = not self.busy and (armed or state["sleepDisabled"])
        self.off_button.setEnabled_(can_off)
        self.off_sleep_button.setEnabled_(can_off)
        self.footer.setStringValue_(f"逻辑：{pretty_path(SCRIPT)}" if SCRIPT else "⚠️ 找不到 bin/预启动")

    def _render_rows(self, state):
        """八条体检。顺序固定，视觉从上往下由重到轻。"""
        armed = state["armed"]
        rows = []

        # 1) 系统睡眠 —— 没上膛时它是"正常"，不该报警
        if state["sleepDisabled"]:
            rows.append(("moon.zzz.fill", "系统睡眠已关闭（合盖不睡）", ACCENT))
        elif armed:
            rows.append(("moon.fill", "系统睡眠是开的 → 合盖就睡（上膛没生效）", BAD))
        else:
            rows.append(("moon.fill", "系统睡眠：正常（未上膛，本来如此）", DIM))

        # 2) caffeinate
        if state["caffeinateRunning"]:
            rows.append(("cup.and.saucer.fill", "caffeinate 在跑（双保险）", ACCENT))
        elif armed:
            rows.append(("cup.and.saucer.fill", "caffeinate 没跑 —— 不要紧，disablesleep 才是主手段", WARN))
        else:
            rows.append(("cup.and.saucer.fill", "caffeinate 没跑", DIM2))

        # 3) Tailscale
        if state["tailscaleOnline"]:
            rows.append(("network", "Tailscale 在线", ACCENT))
        else:
            backend = (state.get("tailscaleBackend") or "").strip()
            if backend in ("", "Stopped", "NoState"):
                rows.append(("network", "Tailscale 没启动 —— 上膛时会把 App 一起拉起来", WARN))
            elif backend == "NeedsLogin":
                rows.append(("network", "Tailscale 要重新登录 → 在外面连不上", BAD))
            else:
                rows.append(("network", "Tailscale 不在线 → 在外面连不上", BAD))

        # 4) 中继（只在走中继时出现，走直连或未知就不占地方）
        relay = (state.get("tailscaleRelay") or "").strip()
        if relay:
            rows.append(("antenna.radiowaves.left.and.right", f"手机走中继 {relay}（没有直连，会慢）", WARN))

        # 5) 端口
        if state["portListening"]:
            rows.append(("rectangle.connected.to.line.below", "端口 3081 在听", ACCENT))
        else:
            rows.append(("rectangle.connected.to.line.below", "端口 3081 没在听 → 地址打不开", BAD))

        # 6) 默认路由
        iface = state.get("defaultIface") or ""
        if iface.startswith("utun"):
            rows.append((
                "arrow.triangle.branch",
                f"默认路由 {iface} —— 全隧道 VPN 在跑，会挡住 Tailscale、弄坏 IPv6",
                WARN if state["tailscaleOnline"] else BAD,
            ))
        else:
            rows.append(("arrow.triangle.branch", f"默认路由 {iface or '未知'}（正常）", DIM))

        # 7) 电量
        pct = state.get("batteryPercent", 0)
        if state["onACPower"]:
            rows.append(("powerplug.fill", f"插着电（{pct}%）", DIM))
        else:
            rows.append(("battery.50", f"没插电（{pct}%）—— 合盖不睡会耗电", WARN))

        # 8) 守护
        if state["guardInstalled"]:
            rows.append(("checkmark.shield.fill", "守护已装（到点自动销毁）", ACCENT))
        else:
            rows.append(("shield.lefthalf.filled", "守护没装 → 到点不会自动销毁", WARN))

        # 9/11) "有人按住机器"分两档：长时按住的才报警，屏幕亮着顺带按住的只解释
        blockers = (state.get("sleepBlockers") or "").strip()
        if blockers:
            rows.append((
                "exclamationmark.triangle.fill",
                f"{blockers} 长时按住整机睡眠 → 上膛期间机器不会睡、一直耗电",
                BAD if armed else WARN,
            ))
        else:
            rows.append(("minus.circle", "没有程序长时按住整机睡眠", DIM2))

        soft = (state.get("sleepBlockersSoft") or "").strip()
        if soft:
            rows.append(("info.circle", f"{soft} —— 临时的，熄屏或离开一会儿就放", DIM2))

        # 合盖看守：上膛期间合盖不睡，就不会被系统顺带锁屏，必须自己盯
        if armed:
            if state.get("lidWatchRunning"):
                rows.append(("lock.fill", "合盖看守在跑 —— 合上盖子会立刻锁屏", ACCENT))
            else:
                rows.append(("lock.open.fill", "合盖看守没在跑 → 合盖不会锁屏（重新上膛即可）", BAD))
        elif state.get("lidWatchRunning"):
            rows.append(("lock.fill", "合盖看守还残留着（收工时会自己退）", DIM2))

        display_blockers = (state.get("displayBlockers") or "").strip()
        if display_blockers:
            rows.append(("display", f"{display_blockers} 正按住屏幕（上膛时会强制熄屏上锁）", WARN))

        # 行数少于十行时把行距摊开，别在卡片底下留一块空洞
        span_top = CARD_H - 52.0
        span_bottom = 24.0
        pitch = 21.0
        if len(rows) > 1:
            pitch = max(17.0, min(28.0, (span_top - span_bottom) / float(len(rows) - 1)))

        for index, (glyph, text) in enumerate(self.row_views):
            row_y = span_top - index * pitch
            glyph.setFrameOrigin_(AppKit.NSMakePoint(18.0, row_y))
            text.setFrameOrigin_(AppKit.NSMakePoint(40.0, row_y - 1.0))
            if index < len(rows):
                symbol, label, tint = rows[index]
                image = sf_symbol(symbol, 11.0)
                glyph.setImage_(image)
                glyph.setContentTintColor_(tint if image is not None else tint)
                glyph.setHidden_(image is None)
                text.setStringValue_(label)
                text.setTextColor_(tint)
                text.setHidden_(False)
            else:
                glyph.setHidden_(True)
                text.setHidden_(True)

    def _render_url(self, state):
        url = state.get("phoneURL") or ""
        self.url_field.setStringValue_(url or "（Tailscale 没地址，先在电脑上把它修通）")
        self.url_field.setTextColor_(ACCENT if url else DIM2)

    # ---------------- 动作

    @objc.python_method
    def _set_busy(self, busy, note=""):
        self.busy = busy
        if busy:
            self.spinner.startAnimation_(None)
            if note:
                self.log_field.setStringValue_(note)
        else:
            self.spinner.stopAnimation_(None)

    def _pick_duration(self):
        index = self.duration_popup.indexOfSelectedItem()
        presets = {0: "30m", 1: "1h", 2: "2h", 3: "4h", 4: "8h"}
        if index in presets:
            return presets[index]
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("窗口多长？")
        alert.setInformativeText_("例：30m / 90m / 3h / 1d")
        field = AppKit.NSTextField.alloc().initWithFrame_(AppKit.NSMakeRect(0, 0, 220, 24))
        field.setStringValue_("4h")
        alert.setAccessoryView_(field)
        alert.addButtonWithTitle_("好")
        alert.addButtonWithTitle_("取消")
        if alert.runModal() != 1000:  # NSAlertFirstButtonReturn
            return None
        return field.stringValue().strip() or None

    def armTapped_(self, _sender):
        if self.busy:
            return
        duration = self._pick_duration()
        if not duration:
            return
        self._set_busy(True, "正在上膛（会弹一次系统密码框）…")
        run_script(["on", duration], self._after_arm)

    def _after_arm(self, code, output):
        self._set_busy(False)
        tail = strip_ansi(output).strip().splitlines()[-3:]
        self.log_field.setStringValue_(" · ".join(line.strip() for line in tail))
        if code != 0:
            AppKit.NSSound.beep()
        self.reload()

    def offTapped_(self, _sender):
        if self.busy:
            return
        self._set_busy(True, "正在收工…")
        run_script(["off"], self._after_off)

    def _after_off(self, code, output):
        self._set_busy(False)
        self.log_field.setStringValue_(strip_ansi(output).strip().splitlines()[-1:] and
                                       strip_ansi(output).strip().splitlines()[-1] or "")
        if code != 0:
            AppKit.NSSound.beep()
        self.reload()

    def offSleepTapped_(self, _sender):
        """收工 + 立刻睡（等同合盖）。和到期自动销毁走同一条路。"""
        if self.busy:
            return
        self._set_busy(True, "正在收工并睡眠（会熄屏、上锁，然后睡下去）…")
        run_script(["off", "--sleep"], self._after_off)

    def refreshTapped_(self, _sender):
        if self.busy:
            return
        self.log_field.setStringValue_("")
        self.reload()

    def copyTapped_(self, _sender):
        url = (self.state or {}).get("phoneURL") or ""
        if not url:
            return
        board = AppKit.NSPasteboard.generalPasteboard()
        board.clearContents()
        board.setString_forType_(url, AppKit.NSPasteboardTypeString)
        self.log_field.setStringValue_(f"已复制：{url}")


class Delegate(AppKit.NSObject):
    def init(self):
        self = objc.super(Delegate, self).init()
        self.controller = Controller.alloc().init()
        return self

    def applicationDidFinishLaunching_(self, _note):
        self.build_menu()
        self.controller.build()
        icon = self.controller._app_icon()
        if icon is not None:
            AppKit.NSApp().setApplicationIconImage_(icon)
        self.controller.reload()
        self.controller.start_timers()
        AppKit.NSApp().activateIgnoringOtherApps_(True)

    def applicationShouldTerminateAfterLastWindowClosed_(self, _app):
        return True

    def build_menu(self):
        main_menu = AppKit.NSMenu.alloc().init()
        app_item = AppKit.NSMenuItem.alloc().init()
        main_menu.addItem_(app_item)
        app_menu = AppKit.NSMenu.alloc().init()
        app_menu.addItemWithTitle_action_keyEquivalent_("关于预启动", "showAbout:", "")
        app_menu.addItem_(AppKit.NSMenuItem.separatorItem())
        app_menu.addItemWithTitle_action_keyEquivalent_("退出预启动", "terminate:", "q")
        app_item.setSubmenu_(app_menu)
        AppKit.NSApp().setMainMenu_(main_menu)

    def showAbout_(self, _sender):
        alert = AppKit.NSAlert.alloc().init()
        alert.setMessageText_("预启动")
        icon = self.controller._app_icon()
        if icon is not None:
            alert.setIcon_(icon)
        alert.setInformativeText_(
            "出门前上膛一个限时窗口：窗口内合盖不睡、远程连得上；\n"
            "窗口内没用过（或用过之后停手满一个窗口）就自动销毁。\n\n"
            "逻辑全在 bin/预启动，这个窗口只是个壳。\n"
            "命令行等价物：./bin/预启动 on 4h"
        )
        alert.runModal()


# ---------------------------------------------------------------- 入口

SAMPLE_ARMED = {
    "armed": True, "expiresAt": time.time() + 3 * 3600 + 42 * 60, "remainingSeconds": 13322,
    "ttlSeconds": 14400, "lastSeenAt": time.time() - 600, "renewOnUse": False,
    "sleepDisabled": True, "caffeinateRunning": True, "guardInstalled": True,
    "tailscaleOnline": True, "tailscaleBackend": "Running", "tailscaleRelay": "hkg",
    "batteryPercent": 78, "onACPower": True, "phoneURL": DEMO_URL,
    "defaultIface": "en0", "portListening": True, "screenLocked": True,
    "displayBlockers": "", "sleepBlockers": "", "sleepBlockersSoft": "powerd（屏幕亮着）",
    "lidClosed": False, "lidWatchRunning": True, "offSleeps": True,
}
SAMPLE_IDLE = {
    "armed": False, "expiresAt": 0, "remainingSeconds": 0, "ttlSeconds": 14400,
    "lastSeenAt": 0, "renewOnUse": False, "sleepDisabled": False,
    "caffeinateRunning": False, "guardInstalled": True, "tailscaleOnline": True,
    "tailscaleBackend": "Running", "tailscaleRelay": "", "batteryPercent": 78,
    "onACPower": False, "phoneURL": DEMO_URL,
    "defaultIface": "en0", "portListening": True, "screenLocked": False,
    "displayBlockers": "", "sleepBlockers": "", "sleepBlockersSoft": "",
    "lidClosed": False, "lidWatchRunning": False, "offSleeps": True,
}


def snapshot(controller, path):
    """把窗口原样渲成 PNG。用来肉眼验界面，比"看代码猜"靠谱。"""
    AppKit.NSRunLoop.currentRunLoop().runUntilDate_(
        AppKit.NSDate.dateWithTimeIntervalSinceNow_(0.45)
    )
    view = controller.window.contentView()
    bounds = view.bounds()
    rep = view.bitmapImageRepForCachingDisplayInRect_(bounds)
    view.cacheDisplayInRect_toBitmapImageRep_(bounds, rep)
    data = rep.representationUsingType_properties_(AppKit.NSBitmapImageFileTypePNG, {})
    return bool(data.writeToFile_atomically_(path, True))


def main():
    argv = sys.argv[1:]
    selftest = "--selftest" in argv
    app = AppKit.NSApplication.sharedApplication()
    app.setActivationPolicy_(0)             # Regular：进 Dock、有菜单栏
    # 进程是从 python3 起来的，不设这个的话菜单栏会写着 "Python"。
    # Dock 图标同理，从 bundle 里读一张塞进去（.icns 已经在打包时放进 Resources）。
    try:
        AppKit.NSProcessInfo.processInfo().setProcessName_("预启动")
    except Exception:
        pass

    delegate = Delegate.alloc().init()
    app.setDelegate_(delegate)

    if selftest or "--shot" in argv:
        delegate.build_menu()
        controller = delegate.controller
        if "--shot" in argv:
            which = argv[argv.index("--shot") + 1] if len(argv) > argv.index("--shot") + 1 else ""
            idle = which.endswith("idle.png")
            out = which if which.endswith(".png") else "/tmp/预启动.png"
            controller.build()
            controller.state = dict(SAMPLE_IDLE if idle else SAMPLE_ARMED)
            controller.fetched_at = time.time()
            controller.render()
            icon = controller._app_icon()
            if icon is not None:
                AppKit.NSApp().setApplicationIconImage_(icon)
            ok = snapshot(controller, out)
            print(("写了 " if ok else "✗ 写不出来 ") + out)
            return 0 if ok else 1

        controller.build()
        controller.state = dict(SAMPLE_ARMED)
        controller.render()
        print("selftest OK")
        print("script:", SCRIPT)
        print("headline:", controller.state_label.stringValue())
        print("readout:", controller.hero.readout)
        rows = [t.stringValue() for _g, t in controller.row_views if not t.isHidden()]
        print("rows:", len(rows))
        for line in rows:
            print("  -", line)
        return 0

    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
