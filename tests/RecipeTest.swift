import Foundation

@main struct RecipeTest {
    static func main() throws {
        precondition(CommandLine.arguments.count == 2)
        let dir = URL(fileURLWithPath:CommandLine.arguments[1]).appendingPathComponent(UUID().uuidString)
        let store = RecipeStore(root:dir)
        let file = dir.appendingPathComponent("ChannelRecipes.json")
        precondition(!store.dirty && !FileManager.default.fileExists(atPath:file.path))
        precondition(store.recipe["seconds"] as? Int == 300)
        precondition(store.recipe["world"] as? String == "apple_white_lab")
        precondition(store.recipe["aspect"] as? String == "16:9")
        store.draft.aspect="9:16"
        store.channel = "实验频道"
        store.draft.voice = "Meijia"
        store.draft.world = "editorial_paper"
        store.draft.model = "sample"
        store.draft.engine = "codex"
        store.draft.motionEngine = "agy"
        store.draft.motionModel = "demo"
        store.seconds = "167"
        store.outline = "先问后答。"
        precondition(store.dirty)
        store.requestSwitch("product")
        precondition(store.selected == "tech" && store.pending == "product")
        store.cancelSwitch()
        precondition(store.selected == "tech" && store.pending == nil && store.dirty)
        precondition(!FileManager.default.fileExists(atPath:file.path))
        store.requestSwitch("product")
        store.resolveSwitch(saveEdits:true)
        precondition(store.selected == "product" && !store.dirty && store.seconds == "180")
        precondition(store.draft.voice == "Meijia" && store.channel == "实验频道")
        let original = try Data(contentsOf:file)
        let disk = try JSONSerialization.jsonObject(with:original) as! [String:Any]
        let profiles = disk["channels"] as! [[String:Any]]
        let items = profiles[0]["templates"] as! [[String:Any]]
        precondition(items.first{$0["id"] as? String=="tech"}?["referenceSeconds"] as? Int == 167)
        let reloaded = RecipeStore(root:dir)
        precondition(reloaded.recipe["aspect"] as? String == "9:16")
        precondition(reloaded.selected == "product" && reloaded.seconds == "180")
        for invalid in ["","3","7201","63.5","-4","9999999999999999999999"] {
            reloaded.seconds = invalid
            precondition(reloaded.dirty && reloaded.validation != nil)
            reloaded.requestSwitch("tech")
            reloaded.resolveSwitch(saveEdits:true)
            precondition(reloaded.selected == "product" && reloaded.seconds == invalid && reloaded.dirty)
            let raw = try Data(contentsOf:file)
            precondition(original == raw)
        }
        reloaded.requestSwitch("tech")
        reloaded.resolveSwitch(saveEdits:false)
        precondition(reloaded.selected == "tech" && reloaded.seconds == "167" && !reloaded.dirty)
        precondition(reloaded.outline == "先问后答。")
        let config = reloaded.recipe
        precondition(config["voice"] as? String == "Meijia" && config["motionModel"] as? String == "demo" && config["model"] as? String == "sample")
        precondition(config["seconds"] as? Int == 167 && JSONSerialization.isValidJSONObject(config))
        let durations = [4,7200,207,177,90]
        for (i,master) in RecipeStore.masters.enumerated() {
            reloaded.requestSwitch(master.id)
            precondition(reloaded.selected == master.id)
            reloaded.seconds = String(durations[i])
            precondition(reloaded.save() && !reloaded.dirty)
        }
        let all = RecipeStore(root:dir)
        for (i,master) in RecipeStore.masters.enumerated() {
            all.requestSwitch(master.id)
            precondition(all.recipe["seconds"] as? Int == durations[i])
        }
        all.draft.tts = "eleven"
        precondition(!all.save() && all.dirty)
        all.draft.elevenVoice = "demoVoice"
        precondition(all.save() && all.recipe["voice"] as? String == "demoVoice")
        all.draft.tts = "local"
        precondition(all.recipe["voice"] as? String == "Meijia")
        print("PASS 5 copy templates, per-master referenceSeconds 4/7200, 6 invalid values, save/cancel/discard, model, voice, channel and visual space round-trip")
        let broken = Data("{".utf8)
        try broken.write(to:file)
        let bad = RecipeStore(root:dir)
        bad.seconds = "90"
        precondition(!bad.save() && bad.dirty)
        let unchanged = try Data(contentsOf:file)
        precondition(unchanged == broken)
        let cantWrite = RecipeStore(root:file)
        cantWrite.seconds = "33"
        cantWrite.requestSwitch("brief")
        cantWrite.resolveSwitch(saveEdits:true)
        precondition(cantWrite.selected == "tech" && cantWrite.seconds == "33" && !cantWrite.warning.isEmpty)
        print("PASS corrupt storage kept, failed write retained current template and unsaved draft")
    }
}
