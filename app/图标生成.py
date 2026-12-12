#!/usr/bin/env python3
"""画「预启动」的图标：深底 + 薄荷绿的倒数环 + 中间一道闪电。

为什么用画而不是找图：这台机器上没有设计文件，图标要能跟着代码一起进 git、
随时改一版重新生成。AppKit 现成，画完直接出 .icns，零外部依赖。

用法：
    python3 app/图标生成.py                 生成 app/预启动.icns
    python3 app/图标生成.py --png 1024 /tmp/preview.png    只出一张图看效果
"""

import os
import subprocess
import sys

import AppKit

# 主色：薄荷绿。深底上够亮，缩到 16px 也不糊成一片。
MINT = AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(0.16, 0.90, 0.61, 1.0)


def srgb(r, g, b, a=1.0):
    return AppKit.NSColor.colorWithSRGBRed_green_blue_alpha_(r, g, b, a)


def bolt_path(cx, cy, half_w, half_h):
    """闪电：一个七点闭合多边形，坐标系 y 向上。"""
    pts = [
        (0.12, 1.00),
        (-0.58, 0.02),
        (-0.10, 0.02),
        (-0.12, -1.00),
        (0.58, -0.06),
        (0.10, -0.06),
    ]
    path = AppKit.NSBezierPath.bezierPath()
    for i, (px, py) in enumerate(pts):
        point = AppKit.NSMakePoint(cx + px * half_w, cy + py * half_h)
        if i == 0:
            path.moveToPoint_(point)
        else:
            path.lineToPoint_(point)
    path.closePath()
    return path


def draw(size, out_path):
    rep = AppKit.NSBitmapImageRep.alloc(
    ).initWithBitmapDataPlanes_pixelsWide_pixelsHigh_bitsPerSample_samplesPerPixel_hasAlpha_isPlanar_colorSpaceName_bytesPerRow_bitsPerPixel_(
        None, size, size, 8, 4, True, False, AppKit.NSCalibratedRGBColorSpace, 0, 0
    )
    ctx = AppKit.NSGraphicsContext.graphicsContextWithBitmapImageRep_(rep)
    AppKit.NSGraphicsContext.saveGraphicsState()
    AppKit.NSGraphicsContext.setCurrentContext_(ctx)
    ctx.setShouldAntialias_(True)
    if hasattr(ctx, "setImageInterpolation_"):
        ctx.setImageInterpolation_(AppKit.NSImageInterpolationHigh)

    s = float(size)
    cx = cy = s / 2.0

    # ---- 底板：圆角方（Big Sur 那种圆润度），从上到下由深蓝灰落到近黑
    margin = s * 0.055
    plate = AppKit.NSMakeRect(margin, margin, s - 2 * margin, s - 2 * margin)
    radius = plate.size.height * 0.235
    squircle = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
        plate, radius, radius
    )
    squircle.addClip()
    AppKit.NSGradient.alloc().initWithStartingColor_endingColor_(
        srgb(0.006, 0.012, 0.024), srgb(0.078, 0.114, 0.176)
    ).drawInRect_angle_(plate, 90)

    # ---- 环背后的光晕，让薄荷绿有"在发光"的感觉
    ring_r = s * 0.320
    halo_r = s * 0.44
    AppKit.NSGraphicsContext.saveGraphicsState()
    halo = AppKit.NSBezierPath.bezierPathWithOvalInRect_(
        AppKit.NSMakeRect(cx - halo_r, cy - halo_r, halo_r * 2, halo_r * 2)
    )
    AppKit.NSGradient.alloc().initWithStartingColor_endingColor_(
        MINT.colorWithAlphaComponent_(0.11), MINT.colorWithAlphaComponent_(0.0)
    ).drawInBezierPath_relativeCenterPosition_(halo, (0.0, 0.0))
    AppKit.NSGraphicsContext.restoreGraphicsState()

    # ---- 轨道：一整圈暗环，表示"窗口有多长"
    track = AppKit.NSBezierPath.bezierPath()
    track.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_(
        AppKit.NSMakePoint(cx, cy), ring_r, 0.0, 360.0
    )
    track.setLineWidth_(s * 0.072)
    srgb(1.0, 1.0, 1.0, 0.10).set()
    track.stroke()

    # ---- 进度弧：从 12 点开始顺时针 268°，圆头 + 外发光
    arc = AppKit.NSBezierPath.bezierPath()
    arc.appendBezierPathWithArcWithCenter_radius_startAngle_endAngle_clockwise_(
        AppKit.NSMakePoint(cx, cy), ring_r, 90.0, 90.0 - 268.0, True
    )
    arc.setLineWidth_(s * 0.072)
    arc.setLineCapStyle_(1)  # NSLineCapStyleRound
    AppKit.NSGraphicsContext.saveGraphicsState()
    shadow = AppKit.NSShadow.alloc().init()
    shadow.setShadowColor_(MINT.colorWithAlphaComponent_(0.62))
    shadow.setShadowBlurRadius_(s * 0.042)
    shadow.setShadowOffset_(AppKit.NSMakeSize(0.0, 0.0))
    shadow.set()
    MINT.set()
    arc.stroke()
    AppKit.NSGraphicsContext.restoreGraphicsState()

    # ---- 中间的闪电
    bolt = bolt_path(cx, cy, s * 0.185, s * 0.235)
    AppKit.NSGraphicsContext.saveGraphicsState()
    shadow2 = AppKit.NSShadow.alloc().init()
    shadow2.setShadowColor_(MINT.colorWithAlphaComponent_(0.55))
    shadow2.setShadowBlurRadius_(s * 0.030)
    shadow2.setShadowOffset_(AppKit.NSMakeSize(0.0, 0.0))
    shadow2.set()
    srgb(0.62, 1.0, 0.84).set()   # 比环更亮一档，缩到 16px 也不糊成一团
    bolt.fill()
    AppKit.NSGraphicsContext.restoreGraphicsState()

    # ---- 顶部一道极淡的高光，玻璃感
    rim = AppKit.NSBezierPath.bezierPathWithRoundedRect_xRadius_yRadius_(
        plate, radius, radius
    )
    rim.setLineWidth_(max(1.0, s * 0.008))
    srgb(1.0, 1.0, 1.0, 0.09).set()
    rim.stroke()

    AppKit.NSGraphicsContext.restoreGraphicsState()

    data = rep.representationUsingType_properties_(
        AppKit.NSBitmapImageFileTypePNG, {}
    )
    ok = data.writeToFile_atomically_(out_path, True)
    return bool(ok)


VARIANTS = {
    "icon_16x16.png": 16,
    "icon_16x16@2x.png": 32,
    "icon_32x32.png": 32,
    "icon_32x32@2x.png": 64,
    "icon_128x128.png": 128,
    "icon_128x128@2x.png": 256,
    "icon_256x256.png": 256,
    "icon_256x256@2x.png": 512,
    "icon_512x512.png": 512,
    "icon_512x512@2x.png": 1024,
}


def main(argv):
    if "--png" in argv:
        i = argv.index("--png")
        size = int(argv[i + 1])
        out = argv[i + 2]
        draw(size, out)
        print(out)
        return 0

    here = os.path.dirname(os.path.abspath(__file__))
    iconset = os.path.join(here, "预启动.iconset")
    icns = os.path.join(here, "预启动.icns")
    subprocess.run(["rm", "-rf", iconset], check=False)
    os.makedirs(iconset, exist_ok=True)

    cache = {}
    for name, size in VARIANTS.items():
        target = os.path.join(iconset, name)
        if size not in cache:
            draw(size, target)
            cache[size] = target
        else:
            subprocess.run(["cp", cache[size], target], check=True)

    if subprocess.run(["/usr/bin/iconutil", "-c", "icns", iconset, "-o", icns]).returncode != 0:
        print("✗ iconutil 失败", file=sys.stderr)
        return 1
    subprocess.run(["rm", "-rf", iconset], check=False)
    print(icns)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
