import SwiftUI
import OffbeatCore

enum OffbeatTheme {
    static let green = Color(nsColor: .systemGreen)
    static let yellow = Color(nsColor: .systemOrange)
    static let red = Color(nsColor: .systemRed)
    static let blue = Color(nsColor: .systemBlue)
    static let indigo = Color(nsColor: .systemIndigo)
    static let teal = Color(nsColor: .systemTeal)
    static let purple = Color(nsColor: .systemPurple)

    static func recoveryColor(_ score: Double?) -> Color {
        guard let score else { return .secondary }
        if score >= 67 { return green }
        if score >= 34 { return yellow }
        return red
    }

    static func recoveryColor(_ band: RecoveryBand?) -> Color {
        switch band {
        case .recovered: return green
        case .steady: return yellow
        case .runDown: return red
        case nil: return .secondary
        }
    }

    static func vitalStatusColor(_ status: String) -> Color {
        switch status {
        case "in_range": return green
        case "elevated", "low": return red
        case "building_baseline": return yellow
        default: return .secondary
        }
    }
}

enum Formatters {
    static func hoursMinutes(_ hours: Double?) -> String {
        guard let hours else { return "–" }
        let totalMin = Int((hours * 60.0).rounded())
        let h = totalMin / 60
        let m = totalMin % 60
        return "\(h)h \(String(format: "%02d", m))m"
    }

    static func minutes(_ mins: Double?) -> String {
        guard let mins else { return "–" }
        let total = Int(mins.rounded())
        if total >= 60 {
            return "\(total / 60)h \(total % 60)m"
        }
        return "\(total)m"
    }

    static func number(_ value: Double?, decimals: Int = 0, suffix: String = "") -> String {
        guard let value else { return "–" }
        return String(format: "%.\(decimals)f%@", value, suffix)
    }

    static func integer(_ value: Int?, suffix: String = "") -> String {
        guard let value else { return "–" }
        let formatted = NumberFormatter.localizedString(from: NSNumber(value: value), number: .decimal)
        return "\(formatted)\(suffix)"
    }

    static func shortDate(_ iso: String) -> String {
        guard let date = isoParser.date(from: iso) else { return iso }
        return shortDisplay.string(from: date)
    }

    private static let isoParser: DateFormatter = {
        let f = DateFormatter()
        f.calendar = Calendar(identifier: .gregorian)
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd"
        return f
    }()

    private static let shortDisplay: DateFormatter = {
        let f = DateFormatter()
        f.dateFormat = "EEE, MMM d"
        return f
    }()
}

struct SurfaceCard<Content: View>: View {
    let content: Content

    init(@ViewBuilder content: () -> Content) {
        self.content = content()
    }

    var body: some View {
        content
            .padding(16)
            .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12, style: .continuous))
            .overlay(
                RoundedRectangle(cornerRadius: 12, style: .continuous)
                    .strokeBorder(Color.primary.opacity(0.08), lineWidth: 1)
            )
    }
}

struct MetricTile: View {
    let title: String
    let value: String
    let subtitle: String?
    let symbol: String
    let tint: Color

    init(title: String, value: String, subtitle: String? = nil, symbol: String, tint: Color = .accentColor) {
        self.title = title
        self.value = value
        self.subtitle = subtitle
        self.symbol = symbol
        self.tint = tint
    }

    var body: some View {
        SurfaceCard {
            VStack(alignment: .leading, spacing: 6) {
                HStack(spacing: 6) {
                    Image(systemName: symbol)
                        .font(.subheadline.weight(.semibold))
                        .foregroundStyle(tint)
                    Text(title)
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                    Spacer()
                }
                Text(value)
                    .font(.system(size: 24, weight: .semibold, design: .rounded))
                    .monospacedDigit()
                if let subtitle, !subtitle.isEmpty {
                    Text(subtitle)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .lineLimit(1)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

struct RecoveryRing: View {
    let score: Double?
    let size: CGFloat
    let lineWidth: CGFloat

    init(score: Double?, size: CGFloat = 112, lineWidth: CGFloat = 11) {
        self.score = score
        self.size = size
        self.lineWidth = lineWidth
    }

    private var progress: Double {
        max(0, min(1, (score ?? 0) / 100.0))
    }

    var body: some View {
        ZStack {
            Circle()
                .stroke(Color.primary.opacity(0.1), lineWidth: lineWidth)
            Circle()
                .trim(from: 0, to: progress)
                .stroke(
                    OffbeatTheme.recoveryColor(score),
                    style: StrokeStyle(lineWidth: lineWidth, lineCap: .round)
                )
                .rotationEffect(.degrees(-90))
            VStack(spacing: 2) {
                Text(score.map { "\(Int($0.rounded()))%" } ?? "–")
                    .font(.system(size: size * 0.27, weight: .bold, design: .rounded))
                    .monospacedDigit()
                Text("Recovery")
                    .font(.system(size: max(10, size * 0.11), weight: .medium))
                    .foregroundStyle(.secondary)
            }
        }
        .frame(width: size, height: size)
    }
}
