import Foundation
import Testing
@testable import AiraHomeAI

@MainActor
struct LifestylePlanTests {
    @Test func detailsAndPeriodAreDecodedWithoutTurningOldArchiveIntoCurrentPlan() throws {
        let old = try #require(GoalItem(row: ["id":"old", "title":"8주 백엔드 집중", "description":"저장돼 있던 상세 내용", "status":"archived", "source_ref":"backend-focus-8weeks-2026-10-04"]))
        #expect(old.description == "저장돼 있던 상세 내용")
        #expect(old.isStored)
        #expect(!old.isLifestylePlan)
        #expect(!old.canRecordToday)
        #expect(old.reminderKind == "gentle")
        #expect(old.startsOn == nil)
    }

    @Test func futurePlanDoesNotAllowPrematurePracticeAndDraftPreservesScheduledDelivery() throws {
        let item = try #require(GoalItem(row: ["id":"wake", "title":"기상", "description":"07시 기상", "starts_on":"2099-10-26", "ends_on":"2099-11-22", "source_ref":"lifestyle-reset-20991026:wake", "reminder_kind":"scheduled", "reminder_enabled":1, "reminder_weekdays":Array(0...6), "preferred_time":"07:00", "reminder_delivery_mode":"auto"]))
        #expect(item.isLifestylePlan)
        #expect(!item.canRecordToday)
        #expect(item.periodLabel != nil)
        let draft = GoalReminderDraft(goal: item)
        #expect(draft.body["reminder_kind"] as? String == "scheduled")
        #expect(draft.mode == "auto")
        #expect(GoalReminderClock.string(draft.time) == "07:00")
    }

    @Test func descriptionSectionsKeepAllMenusSetsAndLegacyText() {
        let source = "오늘 메뉴를 확인하자.\n\n## 월·수·금·일\n요거트 200g + 달걀 2개\n\n## 화·목·토\n달걀 3개 + 두유 250mL\n\n## 운동\n체스트프레스 3×8~12\n랫풀다운 3×8~12"
        let sections = PracticeDescriptionPart.parse(source)
        #expect(sections.count == 4)
        #expect(sections[1].title == "월·수·금·일")
        #expect(sections[2].body.contains("250mL"))
        #expect(sections[3].body.contains("랫풀다운 3×8~12"))
        #expect(PracticeDescriptionPart.parse("예전 계획\n두 번째 줄").first?.body == "예전 계획\n두 번째 줄")
        #expect(PracticeDescriptionPart.parse("\n\n").isEmpty)
    }

    @Test func oneFolderKeepsActivePausedAndArchivedChildrenTogether() throws {
        let items = try [item("breakfast", time: "07:45"), item("study", status: "paused"), item("bed", status: "archived"),
                         #require(GoalItem(row: ["id": "legacy", "title": "8주 백엔드 집중", "status": "archived", "source_ref": "backend-focus-8weeks-2026-10-04"]))]
        let groups = GoalPlanGroup.groups(from: items)
        #expect(groups.count == 1)
        #expect(groups[0].goals.count == 3)
        #expect(groups[0].title == "10월 24일 한 달 목표")
        #expect(items.filter { $0.planID == nil }.map(\.id) == ["legacy"])
        #expect(!groups[0].allStored)
    }

    @Test func todayShowsOnlyTheDaysEligibleActiveChildrenInTimeOrder() throws {
        let group = try #require(GoalPlanGroup.groups(from: [
            item("exercise", time: "20:00"), item("breakfast", time: "07:45"), item("study", status: "paused"),
            item("bed", status: "archived"), item("review", weekdays: [6])
        ]).first)
        #expect(group.entries(on: "2026-10-23").isEmpty)
        #expect(group.entries(on: "2026-10-24").map(\.id) == ["breakfast", "exercise"])
        #expect(group.entries(on: "2026-10-26").map(\.id) == ["breakfast", "exercise"])
        #expect(group.entries(on: "2026-11-23").map(\.id) == ["breakfast", "exercise"])
        #expect(group.entries(on: "2026-11-24").isEmpty)
        #expect(group.entries(on: "bad date").isEmpty)
    }

    @Test func distinctMonthlyPlansKeepTheirOwnMembers() throws {
        let groups = try GoalPlanGroup.groups(from: [item("study"), item("exercise", plan: "lifestyle-reset-20261123")])
        #expect(groups.count == 2)
        #expect(groups.allSatisfy { $0.goals.count == 1 })
    }

    @Test func folderTitleUsesExecutionDateAndFallsBackToCreationDate() throws {
        let registered = try #require(GoalItem(row: ["id": "old", "title": "일", "source_ref": "lifestyle-reset-old:wake", "created_at": "2026-10-23T12:00:00"]))
        let group = try #require(GoalPlanGroup.groups(from: [registered]).first)
        #expect(group.title == "10월 23일 한 달 목표")
        #expect(try #require(GoalPlanGroup.groups(from: [item("wake")]).first).title == "10월 24일 한 달 목표")
    }

    @Test func categoriesUseStableIdentityWhenTheUserRenamesAPractice() throws {
        let breakfast = try #require(GoalItem(row: ["id": "food", "title": "내가 바꾼 이름", "source_ref": "lifestyle-reset-20261026:breakfast"]))
        #expect(GoalPlanCategory.category(for: breakfast) == .meals)
        #expect(GoalPlanCategory.category(for: try item("exercise")) == .movement)
        #expect(GoalPlanCategory.category(for: try item("care")) == .life)
    }

    private func item(_ suffix: String, time: String = "09:30", status: String = "active", weekdays: [Int] = Array(0...6), plan: String = "lifestyle-reset-20261026") throws -> GoalItem {
        try #require(GoalItem(row: ["id": suffix, "title": suffix, "source_ref": plan + ":" + suffix,
                                    "status": status, "created_at": "2026-10-23T03:08:00", "starts_on": "2026-10-24", "ends_on": "2026-11-23",
                                    "preferred_time": time, "reminder_weekdays": weekdays]))
    }
}
