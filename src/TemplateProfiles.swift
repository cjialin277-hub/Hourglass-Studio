import Foundation

struct CopyBlock: Codable, Equatable, Identifiable {
    var id = "b_" + UUID().uuidString
    var name = "新段落"
    var pattern = ""
    var mustHave = ""
    var preferredTrack = "auto"
    var shots = 1
    var enabled = true
}

struct CopyTemplate: Codable, Equatable, Identifiable {
    var id = "tpl_" + UUID().uuidString
    var name = "自定义模板"
    var origin = "custom"
    var locked = false
    var referenceSeconds = 180
    var outline = "先抛出一个具体问题，给出证据，最后收束观点。"
    var persona = ""
    var rhythm = ""
    var fixedOpening = ""
    var fixedClosing = ""
    var forbiddenWords = [String]()
    var blocks = [CopyBlock]()

    static var seeds:[Self] {
        RecipeStore.masters.map {
            Self(id:$0.id, name:$0.name, origin:"builtin", referenceSeconds:$0.seconds, outline:$0.guide)
        }
    }
    var problem:String? {
        if name.clean.isEmpty {return "请填写模板名称。"}
        if outline.clean.isEmpty || outline.count > 1000 {return "请填写 1 至 1000 字的文案结构。"}
        if !((4...7200).contains(referenceSeconds)) {return "参考时长需为 4 至 7200 的整数秒。"}
        if forbiddenWords.contains(where:{$0.clean.isEmpty}) {return "禁用词不能留空。"}
        if let hit=forbiddenWords.first(where:{word in
            [fixedOpening,fixedClosing].contains{$0.range(of:word.clean,options:.caseInsensitive) != nil}
        }) {return "固定首尾句包含禁用词「\(hit)」，请调整后再保存。"}
        let enabled=blocks.filter(\.enabled)
        if enabled.contains(where:{ $0.name.clean.isEmpty || !(1...240).contains($0.shots) }) {return "请填写段落名称与有效镜数。"}
        if enabled.reduce(0,{$0 + $1.shots}) > 240 {return "启用的段落总镜数不能超过 240。"}
        return nil
    }
    var snapshot: [String:Any] {
        ["id":id,"name":name,"origin":origin,"locked":locked,"referenceSeconds":referenceSeconds,
         "outline":outline,"persona":persona,"rhythm":rhythm,"fixedOpening":fixedOpening,
         "fixedClosing":fixedClosing,"forbiddenWords":forbiddenWords,
         "blocks":blocks.map { b -> [String:Any] in
             ["id":b.id,"name":b.name,"pattern":b.pattern,"mustHave":b.mustHave,
              "preferredTrack":b.preferredTrack,"shots":b.shots,"enabled":b.enabled]
         }]
    }
}

struct ChannelProfile: Codable, Equatable, Identifiable {
    var id = "ch_default"
    var name = "科技口播"
    var settings = RecipeSettings()
    var activeTemplateId = "tech"
    var templates = CopyTemplate.seeds
    var legacyProject:String?

    mutating func fillSeeds() {
        for m in CopyTemplate.seeds where !templates.contains(where:{$0.id==m.id}) {
            templates.append(m)
        }
    }

    var validIdentity:Bool {
        guard id.range(of:"^[A-Za-z0-9_-]{1,128}$",options:.regularExpression) != nil,
              RecipeStore.worlds.contains(settings.world), templates.contains(where:{$0.id==activeTemplateId}),
              Set(templates.map(\.id)).count == templates.count else{return false}
        return templates.allSatisfy { item in
            !item.id.clean.isEmpty && Set(item.blocks.map(\.id)).count==item.blocks.count
        }
    }
}

struct ProfileBook:Codable {
    var schema=2
    var activeChannelId="ch_default"
    var channels=[ChannelProfile()]
    var valid:Bool {
        schema==2 && channels.allSatisfy(\.validIdentity) &&
        Set(channels.map(\.id)).count==channels.count && channels.contains{$0.id==activeChannelId}
    }
    static func read(_ file:URL)throws -> Data {
        guard WorkspacePath.resolved(file).path==file.path,
              try file.resourceValues(forKeys:[.isRegularFileKey]).isRegularFile==true else {throw CocoaError(.fileReadNoPermission)}
        return try Data(contentsOf:file)
    }
    static func load(_ file:URL)throws -> Self {
        let raw=try read(file)
        struct Version:Decodable {var schema:Int?}
        let d=JSONDecoder()
        if let version=try d.decode(Version.self,from:raw).schema, version != 1 {
            var book=try d.decode(Self.self,from:raw)
            guard book.valid else{throw CocoaError(.fileReadCorruptFile)}
            for i in book.channels.indices {book.channels[i].fillSeeds()}
            return book
        }
        return Self(channels:[try d.decode(LegacyProfile.self,from:raw).upgraded()])
    }
}

// A 138 single profile or one entry from the 132 offline migration catalog.
// Never rewrite a legacy file until the user commits an explicit edit or switch.
struct LegacyProfile:Decodable {
    struct OldCopy:Decodable {var referenceSeconds:Int;var outline:String}
    var channel:String
    var settings:RecipeSettings
    var active:String
    var copies:[String:OldCopy]
    var templates:[CopyTemplate]?
    var activeTemplateId:String?
    var legacyProject:String?
    func upgraded() throws -> ChannelProfile {
        var p=ChannelProfile(name:channel,settings:settings,activeTemplateId:activeTemplateId ?? active,
                             templates:templates ?? [],legacyProject:legacyProject)
        p.fillSeeds()
        for i in p.templates.indices {
            let t=p.templates[i]
            if t.origin=="builtin", let old=copies[t.id] {
                p.templates[i].referenceSeconds=old.referenceSeconds
                p.templates[i].outline=old.outline
            }
        }
        guard p.validIdentity else{throw CocoaError(.fileReadCorruptFile)}
        return p
    }
}
