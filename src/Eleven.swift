import SwiftUI
import Foundation
import CryptoKit

extension Direct {
    static func credentialSaved(_ endpoint:String)->Bool {
        #if KEYCHAIN_TEST
        guard Vault.fixture != nil else{return false}
        #endif
        return Vault().contains(endpoint)
    }
    static var defaultElevenModel:String {
        credentialSaved(oauthService) ? "eleven_v4":"eleven_multilingual_v2"
    }
    static func hasElevenCredential()->Bool {
        [oauthService,voiceService,creativeService].contains(where:credentialSaved) ||
        ["ELEVENLABS_API_KEY","ELEVENLABS_CREATIVE_TOKEN"].contains{!(Package.env[$0] ?? "").isEmpty}
    }
    // Strict field allowlist: never store an API response wholesale.
    static func checkedOAuth(_ raw:JSON)throws->JSON {
        func token(_ key:String)->String?{
            guard let token=raw[key] as? String,(1...8192).contains(token.utf8.count),
                  token.utf8.allSatisfy({$0>32 && $0<127}) else{return nil}
            return token
        }
        guard let access=token("access"),let expiry=raw["expiry"] as? NSNumber,expiry.doubleValue.isFinite,
              CFGetTypeID(expiry) != CFBooleanGetTypeID(),expiry.doubleValue>0,expiry.doubleValue<9_007_199_254_740_992 else{
            throw Failure(info:"云端授权无效，请重新登录 ElevenLabs。")
        }
        var value:JSON=["access":access,"expiry":expiry]
        if let refresh=token("refresh"){value["refresh"]=refresh}
        else if raw["refresh"] != nil && raw["refresh"] as? String != "" {
            throw Failure(info:"云端续期凭据无效，请重新登录 ElevenLabs。")
        }
        return value
    }
    static func decodeOAuth(_ string:String)throws->JSON {
        guard let raw=try? JSONSerialization.jsonObject(with:Data(string.utf8)) as? JSON else{
            throw Failure(info:"云端授权无法读取，请重新登录 ElevenLabs。")
        }
        return try checkedOAuth(raw)
    }
    static func storeOAuth(_ raw:JSON,vault:Vault=Vault())throws {
        let safe=try checkedOAuth(raw)
        let data=try JSONSerialization.data(withJSONObject:safe,options:[.sortedKeys,.withoutEscapingSlashes])
        try vault.store(String(decoding:data,as:UTF8.self),oauthService)
    }
    static func elevenCredentials(speech:Bool,interactive:Bool,vault:Vault)throws->JSON {
        var credentials:JSON=[:]
        if let raw=try vault.readIfPresent(oauthService,interactive:interactive){
            credentials["_elevenOAuth"]=try decodeOAuth(raw)
        }
        func value(_ endpoint:String,_ varName:String)throws->String?{
            if let token=try vault.readIfPresent(endpoint,interactive:interactive){return token}
            if let token=Package.env[varName],!token.isEmpty{return token}
            return nil
        }
        if speech {credentials["_elevenKey"]=try value(voiceService,"ELEVENLABS_API_KEY")}
        credentials["_creativeToken"]=try value(creativeService,"ELEVENLABS_CREATIVE_TOKEN")
        return credentials
    }
}

/// Single foreground request for the application. All UI entry points observe the same pending login.
final class ElevenConnection: ObservableObject {
    static let shared=ElevenConnection()
    @Published private(set) var busy=false
    @Published private(set) var note=""
    @Published private(set) var voices=[JSON]()
    @Published private(set) var account:JSON=[:]
    @Published private(set) var linked=false
    // Only a foreground login or sync may inspect the credential. Retain just the capability.
    @Published private(set) var renewable:Bool?
    var renewalNote:String {
        guard linked else{return "登录后可检查续期状态。"}
        guard let renewable else{return "续期状态待确认，请刷新余额与状态。"}
        return renewable ? "已配置自动续期。":"无续期凭据，授权到期后需重新登录。"
    }
    private func updateRenewal(_ token:JSON?) {
        linked=token != nil
        renewable=token.map{!(($0["refresh"] as? String) ?? "").isEmpty}
    }
    // Only the main queue mutates this history. Keep fingerprints, never a
    // second set of credentials. An older parallel worker may adopt a successor
    // from this login, but must never borrow a replacement account.
    private var predecessors=[SHA256.Digest]()
    private var successor:SHA256.Digest?
    private func fingerprint(_ token:JSON)throws->SHA256.Digest {
        let checked=try Direct.checkedOAuth(token)
        let values=[checked["access"] as? String ?? "", checked["refresh"] as? String ?? ""]
        return SHA256.hash(data:try JSONSerialization.data(withJSONObject:values))
    }
    func credentialForRenewal(_ previous:JSON)throws->JSON {
        let stored=try Direct.decodeOAuth(Direct.Vault().read(Direct.oauthService,interactive:false))
        let expected=try fingerprint(previous),current=try fingerprint(stored)
        guard expected==current || (current==successor && predecessors.contains(expected)) else{
            throw Direct.Failure(info:"ElevenLabs 账号已更换，请重新开始本次操作。")
        }
        return stored
    }
    func persistRenewal(_ new:JSON,replacing previous:JSON)throws {
        let current=try credentialForRenewal(previous)
        let oldID=try fingerprint(previous),newID=try fingerprint(new)
        guard try fingerprint(current)==oldID else{
            throw Direct.Failure(info:"ElevenLabs 授权已更新，请重试。")
        }
        do{try Direct.Vault().replaceOAuth(new)}
        catch{note=error.localizedDescription;throw error}
        if predecessors.count>=128 {predecessors.removeFirst()}
        predecessors.append(oldID)
        successor=newID
        updateRenewal(new)
    }
    private var ticket=UUID()
    private var folder:URL {Package.home.appendingPathComponent("Catalogs")}
    private func cache(_ name:String)->URL? {
        let file=folder.appendingPathComponent("elevenlabs-"+name+".json")
        return WorkspacePath.resolved(file).path==file.path ? file:nil
    }
    private func load(_ name:String)->Any?{
        guard let url=cache(name),let size=try? url.resourceValues(forKeys:[.fileSizeKey]).fileSize,
              size<=4*1024*1024,let data=try? ProfileBook.read(url) else{return nil}
        return try? JSONSerialization.jsonObject(with:data)
    }
    func reload(){
        linked=Direct.credentialSaved(Direct.oauthService)
        if !linked {renewable=nil}
        guard linked || Direct.hasElevenCredential() else{account=[:];voices=[];return}
        account=load("account") as? JSON ?? [:]
        voices=load("voices") as? [JSON] ?? []
    }
    var status:String {
        guard linked || !account.isEmpty else{return "尚未登录云端"}
        var parts=[linked ? "ElevenLabs MCP 已授权":"已同步订阅 · 未登录 MCP"]
        if let tier=account["tier"] as? String,!tier.isEmpty{parts.append(tier)}
        if let used=account["used"] as? Int,let max=account["limit"] as? Int,max>0{
            parts.append("已用 \(used) / \(max) 字符")
        }
        return parts.joined(separator:" · ")
    }
    func cancel() {
        guard busy else{return}
        ticket=UUID()
        Portal.cancelConnect()
        busy=false;note="已取消等待。"
    }
    private func clearCache(_ names:[String])throws {
        for name in names{
            guard let url=cache(name),(try? url.resourceValues(forKeys:[.isRegularFileKey]).isRegularFile)==true else{continue}
            try FileManager.default.removeItem(at:url)
        }
    }
    func manualChanged(){
        guard !linked else{return}
        account=[:];voices=[];note=""
        do{try clearCache(["account","voices"])}catch{note="旧目录未能移除，请重新同步。"}
    }
    func remove() {
        guard !busy else{return}
        do {
            try Direct.Vault().remove(Direct.oauthService)
            predecessors=[];successor=nil
            updateRenewal(nil);account=[:];voices=[];note="已移除本机云端授权。"
            try clearCache(["account","voices"])
        }catch{note=error.localizedDescription}
    }
    func start(_ operation:String,changed:@escaping ()->Void = {}){
        guard !busy else{return}
        let login=operation=="elevenOAuthLogin"
        guard login || operation=="elevenVoices" || operation=="elevenAccount" else{return}
        var request:JSON=["op":operation]
        if !login{
            do{
                let creds=try Direct.elevenCredentials(speech:true,interactive:true,vault:Direct.Vault())
                updateRenewal(creds["_elevenOAuth"] as? JSON)
                guard !creds.isEmpty else{note="请先登录 ElevenLabs 云端或保存密钥。";return}
                request.merge(creds){_,v in v}
            }catch{note=error.localizedDescription;return}
        }
        ticket=UUID()
        let requestID=ticket
        busy=true
        note=login ? "请在浏览器完成授权，最多等待 5 分钟。":"正在同步 ElevenLabs…"
        Portal.connect(request){[weak self] reply in
            guard let self,self.ticket==requestID else{return}
            self.busy=false
            guard let value=reply["value"] as? JSON else{
                self.note=reply["error"] as? String ?? "连接失败，请稍后再试。"
                return
            }
            do{
                try self.accept(value,login:login)
                changed()
            }catch{self.note=error.localizedDescription}
        }
    }
    // Rotation may succeed before a later account or voice query fails.
    func accept(_ value:JSON,login:Bool)throws {
        if let token=value["_elevenOAuth"] as? JSON {
            try Direct.storeOAuth(token)
            predecessors=[];successor=nil
            updateRenewal(token)
        }else if login{throw Direct.Failure(info:"未收到云端授权，请重新登录。")}
        if login {
            // Switching accounts must not leave voices from the previous workspace selectable.
            voices=[];account=[:]
            try clearCache(["voices"])
        }
        if let state=value["account"] as? JSON {account=state}
        if let items=value["voices"] as? [JSON]{voices=items}
        if let error=value["error"] as? String {note=error}
        else if value["voices"] != nil {note="已同步 \(voices.count) 条声线。"}
        else{note=login ? "授权已存入本机钥匙串，可同步声线。":"已更新账户状态。"}
    }
}

private final class ElevenOptions:ObservableObject {
    @Published var remove=false
    @Published var manual=false
}

struct ElevenPanel:View {
    let changed:()->Void
    var disabled=false
    @ObservedObject private var link=ElevenConnection.shared
    @StateObject private var options=ElevenOptions()
    var body:some View {
        VStack(alignment:.leading,spacing:8){
            Text("配音与数字人 · ElevenLabs").font(.headline)
            Label(link.status,systemImage:link.linked ? "checkmark.circle.fill":"person.crop.circle")
                .font(.caption).foregroundStyle(link.linked ? Color.green:muted)
            if link.busy {
                HStack{ProgressView().controlSize(.small);Button("取消等待"){link.cancel()}}
            } else {
                HStack {
                    Button(link.linked ? "切换云端账号":"浏览器登录 MCP"){link.start("elevenOAuthLogin",changed:changed)}.buttonStyle(.borderedProminent)
                    if link.linked {Button("退出"){options.remove=true}}
                }.disabled(disabled)
                HStack {
                    Button("刷新余额与状态"){link.start("elevenAccount",changed:changed)}
                    Button("同步声线"){link.start("elevenVoices",changed:changed)}
                }.disabled(disabled)
            }
            if !link.note.isEmpty{Text(link.note).font(.caption).fixedSize(horizontal:false,vertical:true)}
            MediaSecret(title:"配音 API Key",endpoint:Direct.voiceService,changed:{link.manualChanged();changed()}).disabled(disabled || link.busy)
            DisclosureGroup("高级 · 手动授权"){
                MediaSecret(title:"数字人 Creative Token",endpoint:Direct.creativeService,changed:{link.manualChanged();changed()}).disabled(disabled || link.busy)
            }
            Text(link.renewalNote+"生成配音或数字人可能计费。").font(.caption).foregroundStyle(muted)
        }.onAppear{link.reload()}
        .alert("退出此设备的 ElevenLabs 云端登录？",isPresented:$options.remove){
            Button("取消",role:.cancel){}
            Button("移除授权",role:.destructive){link.remove();changed()}
        }message:{Text("本机配音密钥和手动 Token 会保留。")}
    }
}

struct ElevenSelection:View {
    @Binding var voice:String
    @Binding var model:String
    var inherited:String?=nil
    @ObservedObject private var link=ElevenConnection.shared
    @StateObject private var options=ElevenOptions()
    private static let models=[
        ("eleven_v4","Eleven v4 · 高表现力旗舰"),
        ("eleven_v3","Eleven v3 · 自然情感"),
        ("eleven_multilingual_v2","Multilingual v2 · 经典多语"),
        ("eleven_flash_v2_5","Flash v2.5 · 极速低延迟")
    ]
    private var defaultModel:String{inherited.flatMap{$0.isEmpty ? nil:$0} ?? (link.linked ? "eleven_v4":"eleven_multilingual_v2")}
    private var selected:String{model.isEmpty ? defaultModel:model}
    private var title:String{
        if options.manual{return "自定义模型 ID"}
        let label=Self.models.first{$0.0==selected}?.1 ?? selected
        return model.isEmpty ? (inherited==nil ? "默认 · ":"配方 · ")+label:label
    }
    var body:some View {
        VStack(alignment:.leading,spacing:6){
            HStack{
                TextField("声线 ID",text:$voice).accessibilityLabel("声线 ID")
                Menu("选择声线"){
                    if link.voices.isEmpty {Text("请先刷新声线")}
                    ForEach(link.voices.indices,id:\.self){index in
                        let entry=link.voices[index]
                        if let id=entry["id"] as? String {
                            Button((entry["name"] as? String ?? "声线")+" · "+id){voice=id}
                        }
                    }
                }.fixedSize()
                Button{link.start("elevenVoices")}label:{Image(systemName:"arrow.clockwise")}
                    .disabled(link.busy).help("刷新声线").accessibilityLabel("刷新声线")
            }
            if !link.note.isEmpty{Text(link.note).font(.caption).foregroundStyle(muted).lineLimit(2)}
            HStack{
                Text("配音模型").font(.caption)
                Menu {
                    Button((inherited==nil ? "自动选择":"沿用配方")+" · "+defaultModel){model="";options.manual=false}
                    ForEach(Self.models,id:\.0){pair in
                        Button(pair.1+" ("+pair.0+")"){model=pair.0;options.manual=false}
                    }
                    Button("自定义模型 ID…"){options.manual=true}
                }label:{Text(title).lineLimit(1)}
            }
            if options.manual || (!model.isEmpty && !Self.models.contains(where:{$0.0==model})){
                TextField("自定义模型 ID",text:$model).accessibilityLabel("自定义配音模型 ID")
            }
        }.onAppear{link.reload()}
    }
}
