import AppKit
import AVFoundation
import SwiftUI

/// The collection owns the reusable cells. A selection change never rebuilds the grid.
struct ShotRail: NSViewRepresentable {
    let folder: String
    let shots: [[String:Any]]
    var portrait: Bool { shots.first?["aspect"] as? String == "9:16" }
    let selected: Int
    let select: (Int) -> Void
    let change: (Int,String) -> Void

    func makeNSView(context: Context) -> RailGrid { RailGrid(frame: .zero) }
    func updateNSView(_ view: RailGrid, context: Context) {
        view.apply(self, enabled: context.environment.isEnabled)
    }
}

private let railAccent = NSColor(srgbRed: 74/255, green: 85/255, blue: 215/255, alpha: 1)
private let railInk = NSColor(srgbRed: 0.11, green: 0.12, blue: 0.16, alpha: 1)
private let railTracks = ["card","code","video","avatar"]
private let railNames = ["精工信息卡","代码动画","AI 视频","数字人"]

private struct RailShot: Equatable {
    let line: String, track: String, clip: String, revision: String
    let start: Int, frames: Int, substituted: Bool
    init(_ row: [String:Any], _ cursor: Int) {
        line = row["line"] as? String ?? ""
        track = row["track"] as? String ?? "card"
        clip = row["clip"] as? String ?? ""
        start = max(0, row["start"] as? Int ?? cursor)
        frames = max(1, row["frames"] as? Int ?? 180)
        revision = String(describing: row["renderSeconds"] ?? "")
        substituted = row["substituted"] as? Bool ?? false
    }
}

private func railAsset(_ folder: String, _ name: String) -> URL? {
    guard folder.hasPrefix("/"), !folder.lowercased().contains("/library/application support/hourglass studio"),
          !name.isEmpty, !name.contains("/"), !name.contains("..") else { return nil }
    let url = URL(fileURLWithPath: folder, isDirectory: true).appendingPathComponent(name)
    return WorkspacePath.resolved(url).path == url.path ? url : nil
}

@MainActor final class RailGrid: NSView, NSCollectionViewDataSource {
    let scroll = NSScrollView(), grid = NSCollectionView(), wave = RailWave(frame: .zero)
    private let flow = NSCollectionViewFlowLayout()
    private let ident = NSUserInterfaceItemIdentifier("StoryShot")
    private var channel: ShotRail?
    private var rows = [RailShot]()
    private var enabled = true
    private var reveal = false

    override init(frame: NSRect) {
        super.init(frame: frame)
        appearance = NSAppearance(named: .aqua)
        flow.minimumInteritemSpacing = 12
        flow.minimumLineSpacing = 14
        flow.itemSize = NSSize(width: 260, height: 238)
        grid.collectionViewLayout = flow
        grid.backgroundColors = [.clear]
        grid.isSelectable = false
        grid.autoresizingMask = [.width]
        grid.register(RailItem.self, forItemWithIdentifier: ident)
        grid.dataSource = self
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.documentView = grid
        addSubview(scroll)
        addSubview(wave)
        wave.pick = { [weak self] in self?.choose($0) }
    }
    required init?(coder: NSCoder) { nil }

    override func layout() {
        super.layout()
        wave.frame = NSRect(x: 0, y: 0, width: bounds.width, height: 78)
        scroll.frame = NSRect(x: 0, y: 90, width: bounds.width, height: max(0, bounds.height-90))
        let width = max(1,scroll.contentSize.width)
        let portrait = channel?.portrait == true
        let columns = max(1, floor((width+12)/(portrait ? 236 : 286)))
        let available = floor((width-12*(columns-1))/columns)
        let cell = portrait ? min(258, available) : available
        let photo = portrait ? cell*16/9 : cell*9/16
        let size = NSSize(width: cell, height: floor(photo)+93)
        if flow.itemSize != size {
            flow.itemSize = size
            flow.invalidateLayout()
        }
        if reveal, let index = channel?.selected, rows.indices.contains(index), width > 1 {
            reveal = false
            grid.scrollToItems(at: [IndexPath(item: index, section: 0)], scrollPosition: .nearestHorizontalEdge)
        }
    }

    func apply(_ next: ShotRail, enabled active: Bool) {
        var fresh = [RailShot]()
        for input in next.shots {
            let end = fresh.last.map { $0.start+$0.frames } ?? 0
            fresh.append(RailShot(input, end))
        }
        let switched = next.folder != channel?.folder || next.portrait != channel?.portrait || rows.count != fresh.count
        let changed = rows != fresh
        let moved = next.selected != channel?.selected
        let disabledChanged = enabled != active
        channel = next
        enabled = active
        guard switched || changed || moved || disabledChanged else { return }
        rows = fresh
        wave.update(next.folder, shots: rows, selected: next.selected)
        if switched {
            grid.reloadData()
            scroll.contentView.scroll(to: .zero)
        } else {
            for case let item as RailItem in grid.visibleItems() {
                guard let i = grid.indexPath(for: item)?.item, rows.indices.contains(i) else { continue }
                bind(item, i)
            }
        }
        if switched || moved { reveal = true; needsLayout = true }
    }

    func collectionView(_ collectionView: NSCollectionView, numberOfItemsInSection section: Int) -> Int { rows.count }
    func collectionView(_ collectionView: NSCollectionView, itemForRepresentedObjectAt path: IndexPath) -> NSCollectionViewItem {
        let item = collectionView.makeItem(withIdentifier: ident, for: path) as! RailItem
        bind(item, path.item)
        return item
    }

    private func bind(_ item: RailItem, _ index: Int) {
        guard let model = channel, rows.indices.contains(index) else { return }
        item.card.apply(index, rows[index], model.folder, model.portrait, index == model.selected, enabled)
        item.card.run = { [weak self] track in
            guard let self, self.enabled, self.rows.indices.contains(index) else { return }
            if let track { self.channel?.change(index, track) }
            else { self.choose(index) }
        }
    }
    private func choose(_ index: Int) {
        if enabled, rows.indices.contains(index) { channel?.select(index) }
    }
}

private final class RailItem: NSCollectionViewItem {
    let card = RailCard(frame: .zero)
    override func loadView() { view = card }
    override func prepareForReuse() { super.prepareForReuse(); card.detach() }
}

private final class RailCard: NSView {
    private static let cache: NSCache<NSString,NSImage> = {
        let c = NSCache<NSString,NSImage>()
        c.countLimit = 144
        c.totalCostLimit = 96 * 1024 * 1024
        return c
    }()
    var run: ((String?) -> Void)?
    private var key = ""
    private var loader: Task<Void,Never>?
    private let picture = NSImageView()
    private let caption = NSTextField(wrappingLabelWithString: "")
    private let stamp = NSTextField(labelWithString: "")
    private let popup = NSPopUpButton()
    private let board = NSButton(), redo = NSButton()
    private var track = "card"
    override var isFlipped: Bool { true }

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.cornerRadius = 13
        layer?.masksToBounds = true
        layer?.backgroundColor = NSColor.white.cgColor
        picture.wantsLayer = true
        picture.layer?.backgroundColor = NSColor(white: 0.945, alpha: 1).cgColor
        picture.imageScaling = .scaleProportionallyUpOrDown
        caption.font = .systemFont(ofSize: 13, weight: .medium)
        caption.textColor = railInk
        caption.maximumNumberOfLines = 2
        caption.lineBreakMode = .byTruncatingTail
        stamp.font = .monospacedDigitSystemFont(ofSize: 11, weight: .semibold)
        stamp.textColor = .white
        stamp.wantsLayer = true
        stamp.layer?.backgroundColor = railInk.withAlphaComponent(0.80).cgColor
        stamp.layer?.cornerRadius = 6
        stamp.alignment = .center
        popup.addItems(withTitles: railNames)
        popup.controlSize = .small
        popup.font = .systemFont(ofSize: 12)
        popup.target = self
        popup.action = #selector(switchTrack)
        board.title = "换本地板"
        board.contentTintColor = railAccent
        board.font = .systemFont(ofSize: 12, weight: .medium)
        board.bezelStyle = .rounded
        board.target = self
        board.action = #selector(swap)
        redo.title = ""
        redo.isBordered = false
        redo.image = NSImage(systemSymbolName: "arrow.clockwise", accessibilityDescription: "重做本镜")
        redo.contentTintColor = railAccent
        redo.target = self
        redo.action = #selector(rebuild)
        for v in [picture, caption, stamp, popup, board, redo] as [NSView] { addSubview(v) }
    }
    required init?(coder: NSCoder) { nil }

    override func layout() {
        super.layout()
        let w = bounds.width, h = bounds.height, photo = max(1,h-93)
        picture.frame = NSRect(x: 0,y: 0,width: w,height: photo)
        stamp.frame = NSRect(x: 11,y: 10,width: stamp.fittingSize.width+14,height: 19)
        caption.frame = NSRect(x: 13,y: photo+10,width: max(1,w-26),height: 36)
        popup.frame = NSRect(x: 10,y: h-35,width: max(60,min(133,w-138)),height: 23)
        redo.frame = NSRect(x: w-128,y: h-37,width: 30,height: 25)
        board.frame = NSRect(x: w-96,y: h-38,width: 88,height: 28)
    }

    // The picture and labels are passive. Leave the three controls independent.
    override func hitTest(_ point: NSPoint) -> NSView? {
        guard let target = super.hitTest(point) else { return nil }
        return target === picture || target === caption || target === stamp ? self : target
    }
    override func mouseDown(with event: NSEvent) { run?(nil) }
    @objc private func swap() { run?("card") }
    @objc private func rebuild() { run?(track) }
    @objc private func switchTrack() {
        let index = popup.indexOfSelectedItem
        if let i = railTracks.firstIndex(of: track) { popup.selectItem(at: i) }
        if railTracks.indices.contains(index), railTracks[index] != track { run?(railTracks[index]) }
    }

    func detach() {
        loader?.cancel()
        key = ""
        picture.image = nil
        run = nil
    }

    fileprivate func apply(_ index: Int, _ row: RailShot, _ folder: String, _ portrait: Bool, _ selected: Bool, _ enabled: Bool) {
        layer?.borderWidth = selected ? 2 : 1
        layer?.borderColor = selected ? railAccent.cgColor : NSColor(white: 0.88, alpha: 1).cgColor
        board.isEnabled = enabled; redo.isEnabled = enabled; popup.isEnabled = enabled
        track = row.track
        popup.selectItem(at: railTracks.firstIndex(of: track) ?? 0)
        stamp.stringValue = String(format:"%02d   %.1f 秒", index+1, Double(row.frames)/60) + (row.substituted ? "  ·  替补" : "")
        caption.stringValue = row.line
        caption.toolTip = row.line
        redo.toolTip = "使用原轨道重做第 \(index+1) 镜"
        board.toolTip = "将第 \(index+1) 镜换为本地信息卡"
        popup.toolTip = "更换轨道并重做本镜"
        let identity = folder + "/" + row.clip + "#" + row.revision
        guard key != identity else { return }
        needsLayout = true
        key = identity
        loader?.cancel()
        picture.image = Self.cache.object(forKey: identity as NSString)
        guard picture.image == nil, let file = railAsset(folder, row.clip) else { return }
        loader = Task { [weak self] in
            let gen = AVAssetImageGenerator(asset: AVURLAsset(url: file))
            gen.appliesPreferredTrackTransform = true
            gen.maximumSize = portrait ? CGSize(width: 396,height: 704) : CGSize(width: 704,height: 396)
            gen.requestedTimeToleranceBefore = CMTime.positiveInfinity
            gen.requestedTimeToleranceAfter = gen.requestedTimeToleranceBefore
            let t = CMTime(value: Int64(row.frames/2),timescale: 60)
            guard !Task.isCancelled, let (cg,_) = try? await gen.image(at: t), !Task.isCancelled else { return }
            let image = NSImage(cgImage: cg, size: .zero)
            Self.cache.setObject(image, forKey: identity as NSString, cost: cg.bytesPerRow * cg.height)
            if self?.key == identity { self?.picture.image = image }
        }
    }
}

final class RailWave: NSView {
    var pick: ((Int) -> Void)?
    private var folder: String?
    private var shots = [RailShot]()
    private var selected = -1
    private var loader: Task<Void,Never>?
    private(set) var peaks = [Float]()
    private var duration: Int { shots.last.map { max(1, $0.start + $0.frames) } ?? 1 }
    private var extent: CGFloat { max(1,bounds.width-32) }
    private func x(_ frame: Int) -> CGFloat { 16 + extent*CGFloat(frame)/CGFloat(duration) }

    fileprivate func update(_ directory: String, shots: [RailShot], selected: Int) {
        self.shots = shots
        self.selected = selected
        needsDisplay = true
        guard folder != directory else { return }
        folder = directory
        loader?.cancel()
        peaks = []
        guard let url = railAsset(directory, "master.wav") else { return }
        loader = Task { [weak self] in
            let values = await Self.read(url)
            guard !Task.isCancelled, self?.folder == directory else { return }
            self?.peaks = values
            self?.needsDisplay = true
        }
    }

    nonisolated private static func read(_ url: URL) async -> [Float] {
        guard let audio = try? AVAudioFile(forReading: url), audio.length > 0,
              let buffer = AVAudioPCMBuffer(pcmFormat: audio.processingFormat,frameCapacity: 8192) else { return [] }
        var bins = [Float](repeating: 0,count: 1536)
        let frames = Int(audio.length)
        var i = 0
        while i < frames && !Task.isCancelled {
            do { try audio.read(into: buffer) } catch { return [] }
            guard buffer.frameLength > 0, let channel = buffer.floatChannelData?[0] else { break }
            for j in 0..<Int(buffer.frameLength) {
                let n = min(1535,(i+j)*1536/frames)
                bins[n] = max(bins[n], abs(channel[j]))
            }
            i += Int(buffer.frameLength)
        }
        let maxPeak = max(0.01, bins.max() ?? 0)
        return bins.map { sqrt($0 / maxPeak) }
    }

    func index(at localX: CGFloat) -> Int? {
        guard !shots.isEmpty else { return nil }
        let frame = (localX-16) / extent * CGFloat(duration)
        return shots.lastIndex { CGFloat($0.start) <= frame } ?? 0
    }
    override func mouseDown(with event: NSEvent) {
        if let i = index(at: convert(event.locationInWindow, from: nil).x) { pick?(i) }
    }
    override func draw(_ dirtyRect: NSRect) {
        NSColor.white.setFill()
        NSBezierPath(roundedRect: bounds, xRadius: 12,yRadius: 12).fill()
        func label(_ name: String, _ left: CGFloat) {
            (name as NSString).draw(at: NSPoint(x:left,y:51), withAttributes:[
                .font:NSFont.monospacedDigitSystemFont(ofSize: 12, weight: .medium),.foregroundColor:railInk])
        }
        label("配音时间轴",16)
        guard !shots.isEmpty else { return }
        let secs = duration/60
        label(String(format:"%02d:%02d",secs/60,secs%60),bounds.width-57)
        let selectedShot = shots.indices.contains(selected) ? shots[selected] : nil
        var region = NSRect.zero
        if let row = selectedShot {
            region = NSRect(x: x(row.start),y: 7,width: max(1,x(row.start+row.frames)-x(row.start)),height: 38)
            railAccent.withAlphaComponent(0.10).setFill()
            NSBezierPath(roundedRect: region,xRadius: 4,yRadius: 4).fill()
            label(String(format:"第 %02d 镜  ·  %.2f – %.2f 秒",selected+1,Double(row.start)/60,Double(row.start+row.frames)/60),110)
        }
        for row in shots.dropFirst() {
            NSColor(white: 0.82,alpha: 1).setFill()
            NSRect(x: x(row.start),y: 7,width: 1,height: 38).fill()
        }
        for i in 0..<Int(extent/3) {
            let left = 16 + CGFloat(i)*3
            let sample = peaks.isEmpty ? 0 : peaks[min(peaks.count-1, Int(CGFloat(peaks.count)*CGFloat(i)*3/extent))]
            let h = max(1,CGFloat(sample)*32)
            railAccent.withAlphaComponent(region.contains(NSPoint(x:left,y:26)) ? 1 : 0.36).setFill()
            NSRect(x:left,y:26-h/2,width:2,height:h).fill()
        }
    }
}
