import SwiftUI

struct ConditionResultView: View {
    let condition: ConditionSummary?
    var compact = false

    var body: some View {
        VStack(alignment: .leading, spacing: compact ? 4 : 6) {
            Text(condition?.resultTitle ?? "컨디션 — · 수면 기록 필요")
                .font((compact ? Font.caption : Font.subheadline).weight(.semibold))
                .foregroundStyle(AriaTheme.textPrimary)
                .accessibilityIdentifier("condition-result-title")
            if let duration = condition?.durationResult {
                Text(duration)
                    .font(compact ? .caption : .subheadline)
                    .foregroundStyle(AriaTheme.textSecondary)
                    .accessibilityIdentifier("condition-sleep-duration")
            }
            Text(condition?.deficitResult ?? "취침과 기상을 기록해 주세요.")
                .font(compact ? .caption : .subheadline)
                .foregroundStyle((condition?.deficitMinutes ?? 0) > 0 ? AriaTheme.gold : AriaTheme.textSecondary)
                .accessibilityIdentifier("condition-sleep-deficit")
        }
        .fixedSize(horizontal: false, vertical: true)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}
