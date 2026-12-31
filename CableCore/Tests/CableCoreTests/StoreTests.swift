import XCTest
@testable import CableCore

final class StoreTests: XCTestCase {
    let json = """
    {"generated": 1000, "timezone": "PST", "channels": {"one": [
      {"start": 1000, "episodeEnd": 2330.5, "slotEnd": 2400, "block": "Day",
       "episode": {"id": "a", "series": "A", "season": 1, "number": 2, "title": "Two", "duration": 1200},
       "breaks": [{"at": 600, "ads": [{"file": "90s/x.mp4", "duration": 30}, {"file": "90s/y.mp4", "duration": 15}]},
                  {"at": 1200, "ads": [{"file": "bumpers/one/01.mp4", "duration": 10}]}]},
      {"start": 2400, "episodeEnd": 6000, "slotEnd": 6000, "block": "Day",
       "episode": {"id": "weather-2400", "series": "Weather", "season": 0, "number": 0, "title": "Local Forecast",
                   "duration": 3600, "file": "weather/channel.mp4", "loop": 196, "language": "jpn"}}]}}
    """

    func store() throws -> ScheduleStore {
        let schedule = try JSONDecoder().decode(ServerSchedule.self, from: Data(json.utf8))
        let channel = try JSONDecoder().decode(ChannelDef.self, from: Data(#"{"number": 2, "id": "one", "name": "One", "kind": "weather", "blocks": []}"#.utf8))
        return ScheduleStore(channels: [channel], programs: schedule.programs)
    }

    func testFindsWhatIsOnAndWhatIsNext() throws {
        let store = try store()
        let at = { (t: Double) in Date(timeIntervalSince1970: t) }
        XCTAssertNil(store.current(on: "one", at: at(999)))
        let first = try XCTUnwrap(store.current(on: "one", at: at(1000)))
        XCTAssertEqual(first.episode.id, "a")
        XCTAssertNil(first.episode.language)
        XCTAssertEqual(store.current(on: "one", at: at(2400))?.episode.file, "weather/channel.mp4")
        XCTAssertEqual(store.next(on: "one", after: first)?.episode.language, "jpn")
        XCTAssertNil(store.current(on: "one", at: at(6000)))
        XCTAssertNil(store.current(on: "nowhere", at: at(1000)))
        XCTAssertEqual(store.programs(for: "one", from: at(2399), to: at(2401)).count, 2)
    }

    func testBreaksSplitTheEpisodeOnTheClock() throws {
        let program = try XCTUnwrap(try store().programs(for: "one").first)
        let at = { (t: Double) in program.moment(at: Date(timeIntervalSince1970: 1000 + t)) }
        XCTAssertEqual(at(10), .episode(position: 10, segment: 0))
        XCTAssertEqual(at(600.5), .pause)
        XCTAssertEqual(at(606), .commercial(file: "90s/x.mp4", offset: 5, key: "0-0"))
        XCTAssertEqual(at(640), .commercial(file: "90s/y.mp4", offset: 8, key: "0-1"))
        // The first break runs 1 + 30 + 1 + 15 + 1 = 48 seconds; the episode carries on where it stopped.
        XCTAssertEqual(at(658), .episode(position: 610, segment: 1))
        XCTAssertEqual(at(1250), .commercial(file: "bumpers/one/01.mp4", offset: 1, key: "1-0"))
        XCTAssertEqual(at(1395), .pause)
    }
}
