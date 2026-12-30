import AppKit
import ApplicationServices
import CoreGraphics
import Foundation

struct PermissionReport: Codable {
    let screen_recording: Bool
    let accessibility: Bool
    let frontmost_app: String
    let screen_width: Int
    let screen_height: Int
}

func emitJSON<T: Encodable>(_ value: T) {
    let encoder = JSONEncoder()
    if let data = try? encoder.encode(value), let text = String(data: data, encoding: .utf8) {
        print(text)
    }
}

func mainDisplaySize() -> (Int, Int) {
    let bounds = CGDisplayBounds(CGMainDisplayID())
    return (Int(bounds.width), Int(bounds.height))
}

func frontmostAppName() -> String {
    return NSWorkspace.shared.frontmostApplication?.localizedName ?? "Unknown"
}

func moveCursor(x: Double, y: Double) {
    let point = CGPoint(x: x, y: y)
    let event = CGEvent(mouseEventSource: nil, mouseType: .mouseMoved, mouseCursorPosition: point, mouseButton: .left)
    event?.post(tap: .cghidEventTap)
}

func clickCursor(x: Double, y: Double, doubleClick: Bool) {
    let point = CGPoint(x: x, y: y)
    moveCursor(x: x, y: y)
    usleep(35_000)
    let clicks = doubleClick ? 2 : 1
    for idx in 1...clicks {
        let down = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown, mouseCursorPosition: point, mouseButton: .left)
        down?.setIntegerValueField(.mouseEventClickState, value: Int64(idx))
        let up = CGEvent(mouseEventSource: nil, mouseType: .leftMouseUp, mouseCursorPosition: point, mouseButton: .left)
        up?.setIntegerValueField(.mouseEventClickState, value: Int64(idx))
        down?.post(tap: .cghidEventTap)
        usleep(25_000)
        up?.post(tap: .cghidEventTap)
        if doubleClick && idx == 1 {
            usleep(60_000)
        }
    }
}

func scrollWheel(dx: Int32, dy: Int32) {
    let event = CGEvent(scrollWheelEvent2Source: nil, units: .pixel, wheelCount: 2, wheel1: dy, wheel2: dx, wheel3: 0)
    event?.post(tap: .cghidEventTap)
}

func typeText(_ text: String) {
    for scalar in text.utf16 {
        var ch = scalar
        let down = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: true)
        down?.keyboardSetUnicodeString(stringLength: 1, unicodeString: &ch)
        let up = CGEvent(keyboardEventSource: nil, virtualKey: 0, keyDown: false)
        up?.keyboardSetUnicodeString(stringLength: 1, unicodeString: &ch)
        down?.post(tap: .cghidEventTap)
        up?.post(tap: .cghidEventTap)
        usleep(4_000)
    }
}

let keyCodes: [String: CGKeyCode] = [
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7, "c": 8, "v": 9,
    "b": 11, "q": 12, "w": 13, "e": 14, "r": 15, "y": 16, "t": 17, "1": 18, "2": 19,
    "3": 20, "4": 21, "6": 22, "5": 23, "=": 24, "9": 25, "7": 26, "-": 27, "8": 28,
    "0": 29, "o": 31, "u": 32, "i": 34, "p": 35, "return": 36, "enter": 36, "l": 37,
    "j": 38, "k": 40, "n": 45, "m": 46, "tab": 48, "space": 49, "delete": 51,
    "backspace": 51, "escape": 53, "esc": 53, "left": 123, "right": 124, "down": 125, "up": 126
]

func sendHotkey(key: String, modifiers: String) {
    guard let code = keyCodes[key.lowercased()] else {
        fputs("Unsupported key: \(key)\n", stderr)
        exit(2)
    }
    var flags: CGEventFlags = []
    for mod in modifiers.lowercased().split(separator: ",") {
        switch mod.trimmingCharacters(in: .whitespaces) {
        case "cmd", "command": flags.insert(.maskCommand)
        case "shift": flags.insert(.maskShift)
        case "opt", "option", "alt": flags.insert(.maskAlternate)
        case "ctrl", "control": flags.insert(.maskControl)
        default: break
        }
    }
    let down = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: true)
    down?.flags = flags
    let up = CGEvent(keyboardEventSource: nil, virtualKey: code, keyDown: false)
    up?.flags = flags
    down?.post(tap: .cghidEventTap)
    usleep(20_000)
    up?.post(tap: .cghidEventTap)
}

func renderJarvisIcon(outputPath: String) {
    let size = 1024
    let width = size
    let height = size
    let colorSpace = CGColorSpaceCreateDeviceRGB()
    guard let ctx = CGContext(
        data: nil,
        width: width,
        height: height,
        bitsPerComponent: 8,
        bytesPerRow: width * 4,
        space: colorSpace,
        bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue
    ) else {
        fputs("Could not create CGContext\n", stderr)
        exit(1)
    }

    let rect = CGRect(x: 0, y: 0, width: width, height: height)
    // Rounded macOS icon squircle clip
    let corner: CGFloat = 224
    let bgPath = CGPath(roundedRect: rect.insetBy(dx: 24, dy: 24), cornerWidth: corner, cornerHeight: corner, transform: nil)
    ctx.addPath(bgPath)
    ctx.clip()

    // Deep obsidian-navy radial background
    let bgColors = [
        CGColor(red: 0.04, green: 0.11, blue: 0.19, alpha: 1.0),
        CGColor(red: 0.015, green: 0.035, blue: 0.07, alpha: 1.0)
    ] as CFArray
    if let grad = CGGradient(colorsSpace: colorSpace, colors: bgColors, locations: [0.0, 1.0]) {
        let center = CGPoint(x: 512, y: 512)
        ctx.drawRadialGradient(grad, startCenter: center, startRadius: 40, endCenter: center, endRadius: 620, options: [.drawsAfterEndLocation])
    }

    let cx: CGFloat = 512
    let cy: CGFloat = 512

    // Subtle concentric HUD grid lines
    ctx.setStrokeColor(CGColor(red: 0.16, green: 0.85, blue: 1.0, alpha: 0.16))
    ctx.setLineWidth(2)
    ctx.strokeEllipse(in: CGRect(x: cx - 390, y: cy - 390, width: 780, height: 780))
    ctx.strokeEllipse(in: CGRect(x: cx - 335, y: cy - 335, width: 670, height: 670))

    // Outer segmented cyan arc ring
    let cyan = CGColor(red: 0.17, green: 0.90, blue: 1.0, alpha: 0.95)
    let softCyan = CGColor(red: 0.10, green: 0.72, blue: 0.96, alpha: 0.45)
    let amber = CGColor(red: 1.0, green: 0.69, blue: 0.14, alpha: 0.90)

    ctx.setLineCap(.round)
    ctx.setShadow(offset: .zero, blur: 28, color: CGColor(red: 0.14, green: 0.86, blue: 1.0, alpha: 0.85))
    ctx.setStrokeColor(cyan)
    ctx.setLineWidth(14)
    let segments: [(CGFloat, CGFloat)] = [(0.12, 1.25), (1.72, 2.78), (3.32, 4.45), (4.92, 5.95)]
    for (s, e) in segments {
        ctx.beginPath()
        ctx.addArc(center: CGPoint(x: cx, y: cy), radius: 292, startAngle: s, endAngle: e, clockwise: false)
        ctx.strokePath()
    }

    // Fine telemetry tick marks
    ctx.setShadow(offset: .zero, blur: 0, color: nil)
    for i in 0..<48 {
        let angle = CGFloat(i) * (2.0 * .pi / 48.0)
        let inner: CGFloat = (i % 4 == 0) ? 236 : 246
        let outer: CGFloat = (i % 4 == 0) ? 264 : 258
        ctx.setStrokeColor(i % 12 == 0 ? amber : softCyan)
        ctx.setLineWidth(i % 4 == 0 ? 5 : 2.5)
        ctx.beginPath()
        ctx.move(to: CGPoint(x: cx + cos(angle) * inner, y: cy + sin(angle) * inner))
        ctx.addLine(to: CGPoint(x: cx + cos(angle) * outer, y: cy + sin(angle) * outer))
        ctx.strokePath()
    }

    // Inner amber gimbal arcs
    ctx.setShadow(offset: .zero, blur: 18, color: CGColor(red: 1.0, green: 0.68, blue: 0.12, alpha: 0.65))
    ctx.setStrokeColor(amber)
    ctx.setLineWidth(7)
    for (s, e) in [(0.45, 1.55), (3.60, 4.70)] {
        ctx.beginPath()
        ctx.addArc(center: CGPoint(x: cx, y: cy), radius: 196, startAngle: s, endAngle: e, clockwise: false)
        ctx.strokePath()
    }

    // Luminous reactor ring
    ctx.setShadow(offset: .zero, blur: 36, color: CGColor(red: 0.22, green: 0.92, blue: 1.0, alpha: 0.95))
    ctx.setStrokeColor(cyan)
    ctx.setLineWidth(18)
    ctx.strokeEllipse(in: CGRect(x: cx - 142, y: cy - 142, width: 284, height: 284))

    // Glowing inner core
    let coreColors = [
        CGColor(red: 0.90, green: 0.99, blue: 1.0, alpha: 1.0),
        CGColor(red: 0.17, green: 0.90, blue: 1.0, alpha: 0.92),
        CGColor(red: 0.06, green: 0.48, blue: 0.85, alpha: 0.0)
    ] as CFArray
    if let coreGrad = CGGradient(colorsSpace: colorSpace, colors: coreColors, locations: [0.0, 0.45, 1.0]) {
        ctx.drawRadialGradient(coreGrad, startCenter: CGPoint(x: cx, y: cy), startRadius: 6, endCenter: CGPoint(x: cx, y: cy), endRadius: 112, options: [])
    }

    // Outer subtle bevel border
    ctx.setShadow(offset: .zero, blur: 0, color: nil)
    ctx.setStrokeColor(CGColor(red: 0.17, green: 0.90, blue: 1.0, alpha: 0.35))
    ctx.setLineWidth(6)
    ctx.addPath(bgPath)
    ctx.strokePath()

    guard let image = ctx.makeImage() else {
        fputs("Failed to finalize icon image\n", stderr)
        exit(1)
    }
    let rep = NSBitmapImageRep(cgImage: image)
    guard let png = rep.representation(using: .png, properties: [:]) else {
        fputs("Failed to encode PNG\n", stderr)
        exit(1)
    }
    try? png.write(to: URL(fileURLWithPath: outputPath))
}

let args = CommandLine.arguments
let command = args.count > 1 ? args[1] : "permissions"

switch command {
case "permissions":
    let (w, h) = mainDisplaySize()
    emitJSON(PermissionReport(
        screen_recording: CGPreflightScreenCaptureAccess(),
        accessibility: AXIsProcessTrusted(),
        frontmost_app: frontmostAppName(),
        screen_width: w,
        screen_height: h
    ))
case "request-permissions":
    _ = CGRequestScreenCaptureAccess()
    let opts = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: true] as CFDictionary
    _ = AXIsProcessTrustedWithOptions(opts)
    let (w, h) = mainDisplaySize()
    emitJSON(PermissionReport(
        screen_recording: CGPreflightScreenCaptureAccess(),
        accessibility: AXIsProcessTrusted(),
        frontmost_app: frontmostAppName(),
        screen_width: w,
        screen_height: h
    ))
case "move":
    guard args.count >= 4, let x = Double(args[2]), let y = Double(args[3]) else { exit(2) }
    moveCursor(x: x, y: y)
    print("{\"ok\":true}")
case "click":
    guard args.count >= 4, let x = Double(args[2]), let y = Double(args[3]) else { exit(2) }
    clickCursor(x: x, y: y, doubleClick: false)
    print("{\"ok\":true}")
case "double-click":
    guard args.count >= 4, let x = Double(args[2]), let y = Double(args[3]) else { exit(2) }
    clickCursor(x: x, y: y, doubleClick: true)
    print("{\"ok\":true}")
case "scroll":
    guard args.count >= 4, let dx = Int32(args[2]), let dy = Int32(args[3]) else { exit(2) }
    scrollWheel(dx: dx, dy: dy)
    print("{\"ok\":true}")
case "type-file":
    guard args.count >= 3, let text = try? String(contentsOfFile: args[2], encoding: .utf8) else { exit(2) }
    typeText(text)
    print("{\"ok\":true}")
case "hotkey":
    guard args.count >= 3 else { exit(2) }
    sendHotkey(key: args[2], modifiers: args.count >= 4 ? args[3] : "")
    print("{\"ok\":true}")
case "open-app":
    guard args.count >= 3 else { exit(2) }
    let appName = args[2].trimmingCharacters(in: .whitespacesAndNewlines)
    let candidates = [
        URL(fileURLWithPath: "/Applications/\(appName).app"),
        URL(fileURLWithPath: "/System/Applications/\(appName).app"),
        URL(fileURLWithPath: "/System/Applications/Utilities/\(appName).app"),
        URL(fileURLWithPath: appName)
    ]
    if let appUrl = candidates.first(where: { FileManager.default.fileExists(atPath: $0.path) }) {
        let sema = DispatchSemaphore(value: 0)
        var opened = false
        let config = NSWorkspace.OpenConfiguration()
        config.activates = true
        NSWorkspace.shared.openApplication(at: appUrl, configuration: config) { app, _ in
            opened = (app != nil)
            sema.signal()
        }
        _ = sema.wait(timeout: .now() + 5)
        print("{\"ok\":\(opened ? "true" : "false")}")
    } else {
        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: "/usr/bin/open")
        proc.arguments = ["-a", appName]
        do {
            try proc.run()
            proc.waitUntilExit()
            print("{\"ok\":\(proc.terminationStatus == 0 ? "true" : "false")}")
        } catch {
            print("{\"ok\":false}")
        }
    }
case "icon":
    guard args.count >= 3 else { exit(2) }
    renderJarvisIcon(outputPath: args[2])
    print("{\"ok\":true}")
default:
    fputs("Unknown command: \(command)\n", stderr)
    exit(2)
}
