import Foundation
import AppKit
import SwiftUI
@main @MainActor enum Legacy138 {
    static func main() throws {
        signal(SIGPIPE,SIG_IGN)
        NSApplication.shared.setActivationPolicy(.accessory)
        let root=Package.home
        guard Package.env["ORYN_ISOLATED_PATH"]=="1",root.path==Package.env["ORYN_WORKSPACE"] else{exit(64)}
        let config=root.appendingPathComponent("ChannelRecipes.json")
        let bytes=try Data(contentsOf:config)
        let old=try JSONSerialization.jsonObject(with:bytes) as! JSON
        let text=try String(contentsOf:root.appendingPathComponent("Topics.txt"),encoding:.utf8)
        let m=ChannelModel()
        defer {Portal.close()}
        let r=m.recipes
        precondition(r.persisted && !r.dirty && !r.protectedFile && r.channelId=="ch_default")
        precondition(r.selected==old["active"] as? String && r.channel==old["channel"] as? String && m.topics==text)
        let end=Date().addingTimeInterval(16)
        // refresh publishes the list first. select loads the clock on another queue.
        while (m.files.isEmpty || m.shots.isEmpty) && Date()<end && m.message.isEmpty {
            RunLoop.current.run(until:Date().addingTimeInterval(0.12))
        }
        precondition(m.message.isEmpty && !m.files.isEmpty && !m.shots.isEmpty)
        precondition((try? Data(contentsOf:config))==bytes)
        print("PASS old app profile, topics and films opened",m.files.count)
        let n=m.files.count
        precondition(r.createChannel(clone:true))
        precondition(m.topics.isEmpty && m.files.isEmpty && m.film==nil && m.player==nil)
        let id=r.channelId
        m.topics="新频道选题";m.storeTopics()
        r.requestChannel("ch_default")
        precondition(m.topics==text)
        let time=Date().addingTimeInterval(10)
        while m.files.isEmpty && Date()<time {RunLoop.current.run(until:Date().addingTimeInterval(0.1))}
        precondition(m.files.count==n)
        r.requestChannel(id)
        precondition(m.topics=="新频道选题")
        precondition(RecipeStore(root:root).channelId==id)
        print("PASS independent pools, per-channel list and schema 2 persistence")
    }
}
