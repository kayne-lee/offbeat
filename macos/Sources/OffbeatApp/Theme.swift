import AppKit
import SwiftUI
import OffbeatCore

// MARK: - Design System Tokens (1:1 match with frontend/src/styles.css)

enum OffbeatTheme {
    private static func adaptive(light: NSColor, dark: NSColor) -> Color {
        Color(nsColor: NSColor(name: nil) { appearance in
            appearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua ? dark : light
        })
    }

    private static func hex(_ rgb: UInt32, alpha: CGFloat = 1.0) -> NSColor {
        NSColor(
            srgbRed: CGFloat((rgb >> 16) & 0xFF) / 255.0,
            green: CGFloat((rgb >> 8) & 0xFF) / 255.0,
            blue: CGFloat(rgb & 0xFF) / 255.0,
            alpha: alpha
        )
    }

    // Surfaces & Ink
    static let bg = adaptive(light: hex(0xFBFBFB), dark: hex(0x0C0D10))
    static let surface = adaptive(light: hex(0xFFFFFF), dark: hex(0x17191D))
    static let surface2 = adaptive(light: hex(0xF5F5F5), dark: hex(0x1A1C20))
    static let fg = adaptive(light: hex(0x000000), dark: hex(0xF6F7F9))
    static let body = adaptive(light: hex(0x4D4D4D), dark: hex(0xDADADA))
    static let muted = adaptive(light: hex(0x808080), dark: hex(0x969CA8))
    static let border = adaptive(light: hex(0xEBEBEB), dark: hex(0x282B31))
    static let hairline = adaptive(
        light: NSColor(srgbRed: 0, green: 0, blue: 0, alpha: 0.06),
        dark: NSColor(srgbRed: 1, green: 1, blue: 1, alpha: 0.07)
    )
    static let glass = adaptive(light: hex(0xFBFBFB, alpha: 0.82), dark: hex(0x0C0D10, alpha: 0.80))

    // Accent & Semantic
    static let accent = adaptive(light: hex(0x3478F6), dark: hex(0x3D8FD4))
    static let accentSoft = adaptive(light: hex(0x3478F6, alpha: 0.12), dark: hex(0x5AADFF, alpha: 0.16))
    static let green = adaptive(light: hex(0x34C759), dark: hex(0x30D158))
    static let yellow = adaptive(light: hex(0xFF9F0A), dark: hex(0xFFB340))
    static let red = adaptive(light: hex(0xFF3B30), dark: hex(0xFF6961))

    // High-contrast CTA pill
    static let pillBg = adaptive(light: hex(0x1D1D1F), dark: hex(0xF4F4F4))
    static let pillFg = adaptive(light: hex(0xFFFFFF), dark: hex(0x000000))

    // Sleep stage palette (exact match to styles.css lines 726-729)
    static let stageWake = Color(nsColor: hex(0xFF9F0A))
    static let stageRem = Color(nsColor: hex(0x5AC8FA))
    static let stageLight = Color(nsColor: hex(0x3478F6))
    static let stageDeep = Color(nsColor: hex(0x5856D6))

    // Popover ring accents
    static let ringSleepLight = adaptive(light: hex(0x2E9BE6), dark: hex(0x7AD6FF))
    static let ringRecoveryLight = adaptive(light: hex(0x1FA34A), dark: hex(0x7DF59A))
    static let ringStrainEnd = adaptive(light: hex(0x5B4BE0), dark: hex(0x8B7BFF))
    static let strainHeadroom = adaptive(light: hex(0x5B4BE0, alpha: 0.28), dark: hex(0x9D9BFF, alpha: 0.35))

    // Layout constants
    static let maxContentWidth: CGFloat = 1120
    static let panelRadius: CGFloat = 14
    static let innerCardRadius: CGFloat = 10

    static func recoveryColor(_ score: Double?) -> Color {
        guard let score else { return muted }
        if score >= 67 { return green }
        if score >= 34 { return yellow }
        return red
    }

    static func recoveryColor(_ band: RecoveryBand?) -> Color {
        switch band {
        case .recovered: return green
        case .steady: return yellow
        case .runDown: return red
        case nil: return muted
        }
    }

    static func vitalStatusColor(_ status: String) -> Color {
        switch status {
        case "in_range": return green
        case "elevated", "low": return red
        case "building_baseline": return yellow
        default: return muted
        }
    }
}

// MARK: - ThemePreference SwiftUI helpers

extension ThemePreference {
    var colorScheme: ColorScheme? {
        switch self {
        case .system: return nil
        case .light: return .light
        case .dark: return .dark
        }
    }

    var symbol: String {
        switch self {
        case .system: return "circle.lefthalf.filled"
        case .light: return "sun.max"
        case .dark: return "moon"
        }
    }
}

// MARK: - Brand Mark (matches Panel.tsx <Mark />)

struct OffbeatMark: View {
    var size: CGFloat = 22

    var body: some View {
        ZStack {
            RoundedRectangle(cornerRadius: size * 0.25, style: .continuous)
                .fill(OffbeatTheme.fg)
            ECGPulseShape()
                .stroke(OffbeatTheme.bg, style: StrokeStyle(lineWidth: max(1.5, size * 0.085), lineCap: .round, lineJoin: .round))
        }
        .frame(width: size, height: size)
        .accessibilityHidden(true)
    }

    /// Renders a 256×256 macOS Dock / App Switcher icon matching `AppIcon.icns` (used when running unbundled via `swift run`).
    @MainActor
    static func makeAppIconImage() -> NSImage {
        let size = NSSize(width: 256, height: 256)
        return NSImage(size: size, flipped: true) { rect in
            let inset = rect.insetBy(dx: 24, dy: 24)
            let radius = inset.width * 0.225
            let bg = NSBezierPath(roundedRect: inset, xRadius: radius, yRadius: radius)
            NSColor(srgbRed: 29 / 255.0, green: 29 / 255.0, blue: 31 / 255.0, alpha: 1).setFill()
            bg.fill()

            NSColor(white: 1, alpha: 0.14).setStroke()
            bg.lineWidth = 2
            bg.stroke()

            let sx = inset.width / 24.0
            let sy = inset.height / 24.0
            let pulse = NSBezierPath()
            pulse.move(to: NSPoint(x: inset.minX + 4 * sx, y: inset.minY + 13 * sy))
            pulse.line(to: NSPoint(x: inset.minX + 7.5 * sx, y: inset.minY + 13 * sy))
            pulse.line(to: NSPoint(x: inset.minX + 9.5 * sx, y: inset.minY + 8 * sy))
            pulse.line(to: NSPoint(x: inset.minX + 12.5 * sx, y: inset.minY + 17 * sy))
            pulse.line(to: NSPoint(x: inset.minX + 14.5 * sx, y: inset.minY + 11 * sy))
            pulse.line(to: NSPoint(x: inset.minX + 16 * sx, y: inset.minY + 13 * sy))
            pulse.line(to: NSPoint(x: inset.minX + 20 * sx, y: inset.minY + 13 * sy))
            pulse.lineWidth = max(4, inset.width * 0.085)
            pulse.lineCapStyle = .round
            pulse.lineJoinStyle = .round
            NSColor.white.setStroke()
            pulse.stroke()
            return true
        }
    }

    /// Renders an 18×18 template icon for the macOS menu bar: the bare Offbeat ECG pulse, no frame.
    @MainActor
    static func makeMenuBarTemplateImage() -> NSImage {
        let size = NSSize(width: 18, height: 18)
        let img = NSImage(size: size, flipped: true) { rect in
            let lineWidth: CGFloat = 1.6
            // Pulse bounds in the 24×24 source space, padded by half the stroke so nothing clips.
            let bounds = CGRect(x: 4, y: 8, width: 16, height: 9).insetBy(dx: -lineWidth / 2, dy: -lineWidth / 2)
            let scale = min((rect.width - 2) / bounds.width, (rect.height - 2) / bounds.height)
            let origin = NSPoint(x: rect.midX - bounds.midX * scale, y: rect.midY - bounds.midY * scale)

            func point(_ x: CGFloat, _ y: CGFloat) -> NSPoint {
                NSPoint(x: origin.x + x * scale, y: origin.y + y * scale)
            }

            let pulse = NSBezierPath()
            pulse.move(to: point(4, 13))
            pulse.line(to: point(7.5, 13))
            pulse.line(to: point(9.5, 8))
            pulse.line(to: point(12.5, 17))
            pulse.line(to: point(14.5, 11))
            pulse.line(to: point(16, 13))
            pulse.line(to: point(20, 13))
            pulse.lineWidth = lineWidth
            pulse.lineCapStyle = .round
            pulse.lineJoinStyle = .round
            NSColor.black.setStroke()
            pulse.stroke()
            return true
        }
        img.isTemplate = true
        return img
    }
}

private struct ECGPulseShape: Shape {
    func path(in rect: CGRect) -> Path {
        let sx = rect.width / 24.0
        let sy = rect.height / 24.0
        var p = Path()
        p.move(to: CGPoint(x: 4 * sx, y: 13 * sy))
        p.addLine(to: CGPoint(x: 7.5 * sx, y: 13 * sy))
        p.addLine(to: CGPoint(x: 9.5 * sx, y: 8 * sy))
        p.addLine(to: CGPoint(x: 12.5 * sx, y: 17 * sy))
        p.addLine(to: CGPoint(x: 14.5 * sx, y: 11 * sy))
        p.addLine(to: CGPoint(x: 16 * sx, y: 13 * sy))
        p.addLine(to: CGPoint(x: 20 * sx, y: 13 * sy))
        return p
    }
}

// MARK: - Unified Editorial Panel (matches Panel.tsx)

struct OffbeatPanel<Left: View, Right: View, Content: View>: View {
    @Environment(\.colorScheme) private var colorScheme

    let title: String
    let left: Left
    let right: Right
    let content: Content

    init(
        title: String,
        @ViewBuilder left: () -> Left = { EmptyView() },
        @ViewBuilder right: () -> Right = { EmptyView() },
        @ViewBuilder content: () -> Content
    ) {
        self.title = title
        self.left = left()
        self.right = right()
        self.content = content()
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            HStack(spacing: 10) {
                left
                Text(title)
                    .font(.system(size: 14.5, weight: .medium))
                    .tracking(-0.15)
                    .foregroundStyle(OffbeatTheme.fg)
                    .lineLimit(1)
                    .accessibilityAddTraits(.isHeader)
                Spacer(minLength: 8)
                right
            }
            .padding(.horizontal, 22)
            .frame(minHeight: 50)

            Rectangle()
                .fill(OffbeatTheme.border)
                .frame(height: 1)

            content
        }
        .background(OffbeatTheme.surface)
        .clipShape(RoundedRectangle(cornerRadius: OffbeatTheme.panelRadius, style: .continuous))
        .overlay(
            RoundedRectangle(cornerRadius: OffbeatTheme.panelRadius, style: .continuous)
                .strokeBorder(OffbeatTheme.border, lineWidth: 1)
        )
        .shadow(
            color: Color.black.opacity(colorScheme == .dark ? 0.36 : 0.05),
            radius: colorScheme == .dark ? 18 : 14,
            x: 0,
            y: 6
        )
    }
}

// MARK: - Reusable Badges, Buttons & Containers

struct OffbeatMonoBadge: View {
    let text: String
    var accented: Bool = false

    var body: some View {
        Text(text)
            .font(.system(size: 11, weight: .medium, design: .monospaced))
            .foregroundStyle(accented ? OffbeatTheme.accent : OffbeatTheme.body)
            .padding(.horizontal, 9)
            .padding(.vertical, 4)
            .background(
                Capsule()
                    .fill(accented ? OffbeatTheme.accentSoft : OffbeatTheme.surface2)
            )
            .overlay(
                Capsule()
                    .strokeBorder(accented ? Color.clear : OffbeatTheme.hairline, lineWidth: 1)
            )
    }
}

extension View {
    func offbeatFocusRing<S: Shape>(_ shape: S) -> some View {
        self
            .contentShape(shape)
            .contentShape(.focusEffect, shape)
    }
}

struct OffbeatPillButtonStyle: ButtonStyle {
    enum Variant {
        case dark
        case ghost
    }

    let variant: Variant
    var compact: Bool = false

    func makeBody(configuration: Configuration) -> some View {
        configuration.label
            .font(.system(size: compact ? 13 : 14, weight: .medium))
            .tracking(-0.1)
            .foregroundStyle(variant == .dark ? OffbeatTheme.pillFg : OffbeatTheme.fg)
            .padding(.horizontal, compact ? 14 : 18)
            .padding(.vertical, compact ? 7 : 9)
            .background(
                Capsule()
                    .fill(variant == .dark ? OffbeatTheme.pillBg : OffbeatTheme.surface2)
            )
            .overlay(
                Capsule()
                    .strokeBorder(variant == .ghost ? OffbeatTheme.border : Color.clear, lineWidth: 1)
            )
            .offbeatFocusRing(Capsule())
            .opacity(configuration.isPressed ? 0.82 : 1.0)
            .scaleEffect(configuration.isPressed ? 0.98 : 1.0)
            .animation(.easeOut(duration: 0.14), value: configuration.isPressed)
    }
}

struct OffbeatSegmentedBar<Option: Hashable & Identifiable>: View {
    let options: [Option]
    @Binding var selection: Option
    let label: (Option) -> String

    var body: some View {
        HStack(spacing: 2) {
            ForEach(options) { option in
                let active = selection == option
                Button {
                    withAnimation(.easeOut(duration: 0.16)) {
                        selection = option
                    }
                } label: {
                    Text(label(option))
                        .font(.system(size: 13.5, weight: active ? .medium : .regular))
                        .foregroundStyle(active ? OffbeatTheme.fg : OffbeatTheme.body)
                        .padding(.horizontal, 13)
                        .padding(.vertical, 6)
                        .background(
                            Capsule()
                                .fill(active ? OffbeatTheme.surface : Color.clear)
                        )
                        .overlay(
                            Capsule()
                                .strokeBorder(active ? OffbeatTheme.hairline : Color.clear, lineWidth: 0.5)
                        )
                        .shadow(color: active ? Color.black.opacity(0.08) : .clear, radius: 2, y: 1)
                }
                .buttonStyle(.plain)
                .offbeatFocusRing(Capsule())
                .accessibilityLabel(label(option))
                .accessibilityAddTraits(active ? .isSelected : [])
            }
        }
        .padding(3)
        .background(Capsule().fill(OffbeatTheme.surface2))
        .overlay(Capsule().strokeBorder(OffbeatTheme.hairline, lineWidth: 1))
    }
}

struct OffbeatPageContainer<Content: View>: View {
    let content: Content

    init(@ViewBuilder content: () -> Content) {
        self.content = content()
    }

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 26) {
                content
            }
            .frame(maxWidth: OffbeatTheme.maxContentWidth, alignment: .leading)
            .frame(maxWidth: .infinity)
            .padding(.horizontal, 36)
            .padding(.top, 28)
            .padding(.bottom, 52)
        }
        .background(OffbeatTheme.bg)
    }
}

struct OffbeatEmptyState: View {
    struct Action {
        let title: String
        let perform: () -> Void

        init(_ title: String, perform: @escaping () -> Void) {
            self.title = title
            self.perform = perform
        }
    }

    let title: String
    let message: String
    var primaryAction: Action?
    var secondaryAction: Action?

    init(
        title: String,
        message: String,
        primaryAction: Action? = nil,
        secondaryAction: Action? = nil
    ) {
        self.title = title
        self.message = message
        self.primaryAction = primaryAction
        self.secondaryAction = secondaryAction
    }

    init(
        title: String,
        message: String,
        primaryTitle: String,
        primaryAction: @escaping () -> Void,
        secondaryTitle: String? = nil,
        secondaryAction: (() -> Void)? = nil
    ) {
        self.title = title
        self.message = message
        self.primaryAction = Action(primaryTitle, perform: primaryAction)
        if let secondaryTitle, let secondaryAction {
            self.secondaryAction = Action(secondaryTitle, perform: secondaryAction)
        } else {
            self.secondaryAction = nil
        }
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text(title)
                .font(.system(size: 32, weight: .regular))
                .tracking(-1.0)
                .foregroundStyle(OffbeatTheme.fg)
            Text(message)
                .font(.system(size: 16))
                .foregroundStyle(OffbeatTheme.body)
                .frame(maxWidth: 560, alignment: .leading)

            if primaryAction != nil || secondaryAction != nil {
                HStack(spacing: 10) {
                    if let primaryAction {
                        Button(primaryAction.title, action: primaryAction.perform)
                            .buttonStyle(OffbeatPillButtonStyle(variant: .dark))
                    }
                    if let secondaryAction {
                        Button(secondaryAction.title, action: secondaryAction.perform)
                            .buttonStyle(OffbeatPillButtonStyle(variant: .ghost))
                    }
                }
                .padding(.top, 6)
            }
        }
        .padding(.top, 24)
    }
}

/// Scopes window dragging to the header bar (never hijacks chart scrubbing or selection)
/// and reports macOS Full Screen transitions so the header clears traffic lights only when present.
struct HeaderWindowDragView: NSViewRepresentable {
    var onFullScreenChange: ((Bool) -> Void)?

    func makeNSView(context: Context) -> NSView {
        let view = DragRegionView()
        view.onFullScreenChange = onFullScreenChange
        return view
    }

    func updateNSView(_ nsView: NSView, context: Context) {
        (nsView as? DragRegionView)?.onFullScreenChange = onFullScreenChange
    }

    private final class DragRegionView: NSView {
        var onFullScreenChange: ((Bool) -> Void)?
        private var observers: [NSObjectProtocol] = []

        override var mouseDownCanMoveWindow: Bool { true }

        override func mouseDown(with event: NSEvent) {
            guard let window else { return }
            if event.clickCount == 2 {
                window.zoom(nil)
            } else {
                window.performDrag(with: event)
            }
        }

        override func viewWillMove(toWindow newWindow: NSWindow?) {
            super.viewWillMove(toWindow: newWindow)
            if newWindow == nil {
                removeObservers()
            }
        }

        override func viewDidMoveToWindow() {
            super.viewDidMoveToWindow()
            removeObservers()
            guard let window else { return }
            // Keep dragging scoped strictly to this header region so charts/scroll views remain interactive.
            window.isMovableByWindowBackground = false
            DispatchQueue.main.async { [weak self, weak window] in
                guard let self, let window else { return }
                self.onFullScreenChange?(window.styleMask.contains(.fullScreen))
            }

            let center = NotificationCenter.default
            let names: [Notification.Name] = [
                NSWindow.willEnterFullScreenNotification,
                NSWindow.didEnterFullScreenNotification,
                NSWindow.willExitFullScreenNotification,
                NSWindow.didExitFullScreenNotification
            ]
            for name in names {
                let token = center.addObserver(forName: name, object: window, queue: .main) { [weak self, weak window] note in
                    let noteName = note.name
                    MainActor.assumeIsolated {
                        guard let self, let window else { return }
                        let entering = noteName == NSWindow.willEnterFullScreenNotification
                            || noteName == NSWindow.didEnterFullScreenNotification
                        let exiting = noteName == NSWindow.willExitFullScreenNotification
                            || noteName == NSWindow.didExitFullScreenNotification
                        let isFull = entering ? true : (exiting ? false : window.styleMask.contains(.fullScreen))
                        self.onFullScreenChange?(isFull)
                    }
                }
                observers.append(token)
            }
        }

        private func removeObservers() {
            let center = NotificationCenter.default
            for token in observers {
                center.removeObserver(token)
            }
            observers.removeAll()
        }
    }
}

/// Backwards-compatible alias for scoped drag region.
typealias WindowDragAccessor = HeaderWindowDragView

/// Sleep / recovery / strain gauge shared by the menu bar popover and Today.
struct MetricRing: View {
    let label: String
    let text: String
    let valueText: String
    let fraction: Double?
    let color: Color
    var sub: String? = nil
    var subTitle: String? = nil
    var badge: AnyView? = nil
    var size: CGFloat = 66

    private var lineWidth: CGFloat { max(5, size * 0.09) }
    private var numberSize: CGFloat { size * 0.23 }
    private var compact: Bool { size < 80 }

    var body: some View {
        VStack(spacing: compact ? 6 : 8) {
            ZStack {
                Circle()
                    .stroke(.quaternary, lineWidth: lineWidth)

                if let fraction {
                    Circle()
                        .trim(from: 0, to: min(max(fraction, 0), 1))
                        .stroke(color, style: StrokeStyle(lineWidth: lineWidth, lineCap: .round))
                        .rotationEffect(.degrees(-90))
                }

                Text(text)
                    .font(.system(size: numberSize, weight: .semibold, design: .rounded))
                    .monospacedDigit()
            }
            .frame(width: size, height: size)

            HStack(spacing: 4) {
                Text(label)
                    .font(.system(size: compact ? 11 : 13))
                    .foregroundStyle(OffbeatTheme.muted)
                if let badge { badge }
            }

            if let sub {
                Text(sub)
                    .font(.system(size: compact ? 9.5 : 11.5, design: .monospaced))
                    .foregroundStyle(OffbeatTheme.muted)
                    .lineLimit(1)
                    .help(subTitle ?? "")
            }
        }
        .frame(maxWidth: .infinity)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(label)
        .accessibilityValue(valueText)
    }
}
