// Native, offscreen AppKit benchmark. Uses two local folders A/B, each with 60 real clips.
import AppKit
import Foundation
import QuartzCore

@main @MainActor enum RailPerformance {
    static func main() throws {
        let workspace = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        let frame = NSRect(x: 0,y: 0,width: 1120,height: 714)
        let window = NSWindow(contentRect: frame, styleMask: [.borderless], backing: .buffered, defer: false)
        let view = RailGrid(frame: frame)
        window.contentView = view
        func clock() -> Double { ProcessInfo.processInfo.systemUptime * 1000 }
        func step() {
            view.layoutSubtreeIfNeeded()
            view.displayIfNeeded()
            CATransaction.flush()
        }
        func paint(_ file: String? = nil) throws {
            step()
            let output = view.bitmapImageRepForCachingDisplay(in: view.bounds)!
            view.cacheDisplay(in: view.bounds, to: output)
            if let file {try output.representation(using: .png,properties: [:])!.write(to: workspace.appendingPathComponent(file))}
        }
        func images() -> Int {
            view.grid.visibleItems().filter { cell in
                cell.view.subviews.contains { ($0 as? NSImageView)?.image != nil }
            }.count
        }
        func ready() -> Double {
            let start = clock()
            repeat {
                RunLoop.main.run(until: Date(timeIntervalSinceNow: 0.003))
                step()
                if images() > 0 && images() == view.grid.visibleItems().count && view.wave.peaks.max() ?? 0 > 0 {return clock() - start}
            } while clock() - start < 7000
            print("WAIT",images(),view.grid.visibleItems().count,view.wave.peaks.count, view.grid.frame,view.scroll.frame)
            fflush(stdout)
            fatalError("媒体未加载")
        }
        var picked = -1, changes = [String]()
        func set(_ name: String,_ shot: Int = 0) throws {
            let folder = workspace.appendingPathComponent(name)
            let data = try Data(contentsOf: folder.appendingPathComponent("clock.json"))
            let rows = (try JSONSerialization.jsonObject(with: data) as! [String:Any])["shots"] as! [[String:Any]]
            precondition(rows.count == 60)
            let source = ShotRail(folder: folder.path, shots: rows, selected: shot, select: {picked=$0}, change: {changes.append(String($0)+$1)})
            view.apply(source, enabled: true)
            step()
        }
        func scroll(_ shot: Int) throws {
            view.grid.scrollToItems(at: [IndexPath(item: shot,section: 0)],scrollPosition: .top)
            try paint()
            precondition(view.grid.indexPathsForVisibleItems().contains(IndexPath(item:shot,section:0)),"missing target")
        }

        let begin = clock()
        try set("A")
        try paint()
        let first = clock() - begin
        let firstImages = ready()
        try paint("rail.png")
        let layout = view.grid.collectionViewLayout as! NSCollectionViewFlowLayout
        let ratio = (layout.itemSize.height-93) / layout.itemSize.width
        precondition(abs(ratio-16.0/9)<0.01)
        let initial = view.grid.item(at: IndexPath(item: 0,section: 0))
        try set("A", 1)
        precondition(initial != nil && initial === view.grid.item(at: IndexPath(item: 0,section:0)))
        let second = view.grid.item(at: IndexPath(item:1,section:0))!.view
        for y in [10, 72, 182, 234] {
            let p = NSPoint(x:second.frame.midX,y:CGFloat(y))
            precondition(second.hitTest(p) === second)
        }
        for case let button as NSButton in second.subviews {
            if let menu = button as? NSPopUpButton { menu.selectItem(at:2) }
            if let action = button.action { precondition(button.sendAction(action, to: button.target)) }
        }
        precondition(changes == ["1video","1card","1code"])
        precondition(view.wave.index(at: 16)==0)
        precondition(view.wave.index(at: frame.width - 16)==59)
        view.wave.pick?(2)
        precondition(picked==2)
        let coldBegin = clock()
        try set("B")
        try paint()
        let cold = clock() - coldBegin
        let coldImages = ready()
        try paint("landscape.png")
        let horizontal = (layout.itemSize.height-93) / layout.itemSize.width
        precondition(abs(horizontal-9.0/16)<0.01)
        var sw = [Double](), sc = [Double]()
        for i in 0..<12 {
            let before = clock()
            try set(i % 2 == 0 ? "A":"B")
            try paint()
            sw.append(clock() - before)
            _ = ready()
        }
        for i in [9,15,24,33,42,57,59,48,39,27,18,6,0] {
            let before = clock()
            try scroll(i)
            sc.append(clock() - before)
            _ = ready()
        }
        try set("B", 59)
        precondition(view.grid.indexPathsForVisibleItems().contains(IndexPath(item:59,section:0)))
        func stats(_ values:[Double])->[String:Any] {
            ["n":values.count,"median_ms":values.sorted()[values.count/2],"max_ms":values.max()!]
        }
        let report: [String:Any] = [
            "method":"native AppKit offscreen; includes disk clock load, layout, paint and bitmap snapshot for switch. Async media wait reported separately",
            "shots":60,"worksheet":"portrait 3 clips x20 and horizontal 5 clips x12, each using actual audio for original length",
            "initial_ms":first,"first_images_after_first_paint_ms":firstImages,"cold_switch_ms":cold,
            "uncached_images_after_switch_paint_ms":coldImages,"scroll":stats(sc),"switch":stats(sw),
            "wave_bins":view.wave.peaks.count,"wave_max":view.wave.peaks.max()!,
            "visible_thumbnails":images(),"selection_reuses_cells":true,"hit_and_control_routing":true]
        let json = try JSONSerialization.data(withJSONObject: report,options:[.prettyPrinted,.sortedKeys])
        try json.write(to: workspace.appendingPathComponent("rail.json"))
        print(String(data:json,encoding:.utf8)!)
        withExtendedLifetime(window){}
    }
}
