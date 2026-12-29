import SwiftUI
import Security
import LocalAuthentication
import UniformTypeIdentifiers

// Only public configuration is serialized. Credential values stay in the keychain and worker input.
enum Direct {
    static let oauthService="https://api.us.elevenlabs.io/v1/oauth/token"
    static let voiceService="https://api.elevenlabs.io/v1/text-to-speech"
    static let creativeService="https://api.elevenlabs.io/v1/mcp-creative"
    static let tikhubService="https://api.tikhub.io/api/v1"
    static func monitorKey(interactive:Bool)throws->String? {
        try Vault().readIfPresent(tikhubService,interactive:interactive)
    }
    static let names = ["OpenAI","OpenRouter","DeepSeek","Gemini","Custom"]
    static let urls = ["https://api.openai.com/v1","https://openrouter.ai/api/v1",
                       "https://api.deepseek.com/v1","https://generativelanguage.googleapis.com/v1beta/openai"]
    static func display(_ service:String)->String {service=="Custom" ? "自定义兼容服务":service}
    static func address(_ name:String?,custom:String?=nil) -> String? {
        if name=="Custom"{return validatedCustomAddress(custom ?? "")}
        guard let i=names.firstIndex(of:name ?? names[0]),urls.indices.contains(i) else{return nil}
        return urls[i]
    }
    struct Failure:LocalizedError {
        let info:String
        var errorDescription:String? {info}
    }
    struct Vault {
        private let service:String
        init(){
            #if KEYCHAIN_TEST
            guard let fixture=Self.fixture,let chain=fixture.isolated else{fatalError("测试仅允许独立钥匙串")}
            service=fixture.service;isolated=chain
            #else
            service="studio.oryn.channel.preview.direct"
            #endif
        }
        #if KEYCHAIN_TEST
        static var fixture:Vault?
        // In the separately built test host, observe policy or simulate a native ACL result.
        static var readProbe:((String,Bool)->OSStatus?)?
        static var rotationProbe:((Bool)->OSStatus?)?
        #endif
        #if KEYCHAIN_TEST
        private var isolated:SecKeychain?
        init(testService:String, chain:SecKeychain){service=testService;isolated=chain}
        #endif
        private func query(_ base:String)throws -> [String:Any] {
            let builtIn=(Direct.urls+[Direct.voiceService,Direct.creativeService,Direct.tikhubService,Direct.oauthService]).contains(base)
            guard builtIn || Direct.validatedCustomAddress(base)==base else{throw Failure(info:"请选择受支持的服务。")}
            let baseQuery:[String:Any]=[kSecClass as String:kSecClassGenericPassword,kSecAttrService as String:(builtIn ? service:service+".custom"),kSecAttrAccount as String:base]
            #if KEYCHAIN_TEST
            if let chain=isolated{return baseQuery.merging([kSecMatchSearchList as String:[chain]]){_,v in v}}
            #endif
            return baseQuery
        }
        func store(_ key:String, _ base:String)throws {
            if base==Direct.oauthService { _=try Direct.decodeOAuth(key) }
            let maxLength=base==Direct.oauthService ? 65_536:4_096
            guard (1...maxLength).contains(key.utf8.count),key.utf8.allSatisfy({$0>32 && $0<127}) else {
                throw Failure(info:"密钥为空或含有空格，请重新填写。")
            }
            var q=try query(base)
            #if KEYCHAIN_TEST
            if let chain=isolated{q.removeValue(forKey:kSecMatchSearchList as String);q[kSecUseKeychain as String]=chain}
            #endif
            let data=[kSecValueData as String:Data(key.utf8)]
            q[kSecAttrAccessible as String]=kSecAttrAccessibleWhenUnlockedThisDeviceOnly
            let rc=SecItemAdd(q.merging(data){_,v in v} as CFDictionary,nil)
            if rc == errSecSuccess{return}
            if rc == errSecDuplicateItem, SecItemUpdate(try query(base) as CFDictionary,data as CFDictionary)==errSecSuccess{return}
            throw Failure(info:"未能保存到本机钥匙串，请检查访问权限。")
        }
        // Never add an item on renewal: a user may have signed out mid-request.
        func replaceOAuth(_ token:JSON)throws {
            let safe=try Direct.checkedOAuth(token)
            let bytes=try JSONSerialization.data(withJSONObject:safe,options:[.sortedKeys,.withoutEscapingSlashes])
            var q=try query(Direct.oauthService)
            let context=LAContext()
            context.interactionNotAllowed=true
            q[kSecUseAuthenticationContext as String]=context
            let data=[kSecValueData as String:bytes]
            #if KEYCHAIN_TEST
            let code=Self.rotationProbe?(!context.interactionNotAllowed) ?? SecItemUpdate(q as CFDictionary,data as CFDictionary)
            #else
            let code=SecItemUpdate(q as CFDictionary,data as CFDictionary)
            #endif
            guard code==errSecSuccess else{
                throw Failure(info:"ElevenLabs 续期未能写入钥匙串，请解锁后重新登录。")
            }
        }
        func contains(_ base:String)->Bool{
            guard var q=try? query(base) else{return false}
            q[kSecMatchLimit as String]=kSecMatchLimitOne
            let context=LAContext()
            context.interactionNotAllowed=true
            q[kSecUseAuthenticationContext as String]=context
            q[kSecReturnAttributes as String]=true
            var result:CFTypeRef?
            return SecItemCopyMatching(q as CFDictionary,&result)==errSecSuccess
        }
        func read(_ base:String,interactive:Bool=true)throws->String{
            guard let value=try readIfPresent(base,interactive:interactive) else{
                throw Failure(info:"请先在设置中为该服务保存密钥。")
            }
            return value
        }
        func readIfPresent(_ base:String,interactive:Bool)throws->String?{
            var q=try query(base)
            if !interactive {
                let context=LAContext()
                context.interactionNotAllowed=true
                q[kSecUseAuthenticationContext as String]=context
            }
            q[kSecReturnData as String]=true
            q[kSecMatchLimit as String]=kSecMatchLimitOne
            var result:CFTypeRef?
            #if KEYCHAIN_TEST
            let context=q[kSecUseAuthenticationContext as String] as? LAContext
            let code=Self.readProbe?(base,context?.interactionNotAllowed != true) ?? SecItemCopyMatching(q as CFDictionary,&result)
            #else
            let code=SecItemCopyMatching(q as CFDictionary,&result)
            #endif
            if code==errSecItemNotFound{return nil}
            if code==errSecUserCanceled{throw Failure(info:"已取消钥匙串授权，请重新操作并允许 Oryn 访问所选服务。")}
            guard code==errSecSuccess,let d=result as? Data,let value=String(data:d,encoding:.utf8),!value.isEmpty else{
                throw Failure(info:"请解锁本机钥匙串并允许 Oryn 访问所选服务。")
            }
            return value
        }
        func remove(_ base:String)throws{
            let rc=SecItemDelete(try query(base) as CFDictionary)
            guard rc==errSecSuccess || rc==errSecItemNotFound else{throw Failure(info:"钥匙串未能移除这把密钥。")}
        }
    }
    // Inject only the services needed by this operation. Keys never enter RecipeSettings.
    static func prepared(_ r:JSON, includeWriting:Bool=true, includeMotion:Bool=true,
                         voice:Bool=false, avatar:Bool=false, interactive:Bool=true, hasAvatarImage:Bool=false, vault:Vault=Vault())throws->JSON {
        let engine=r["engine"] as? String ?? "local"
        let motion=r["motionEngine"] as? String ?? ""
        let usesAPI = (includeWriting && engine=="api") || (includeMotion && (motion=="api" || (motion.isEmpty && engine=="api")))
        var result=r.filter{!["_apiKey","_elevenKey","_creativeToken","_elevenOAuth"].contains($0.key)}
        if usesAPI{
            guard let base=r["apiBase"] as? String,urls.contains(base) || validatedCustomAddress(base)==base else{
                throw Failure(info:"请在设置中选择服务或检查自定义 HTTPS 地址。")
            }
            result["_apiKey"]=try vault.read(base,interactive:interactive)
        }
        let speech=voice && ["eleven","elevenlabs"].contains(r["tts"] as? String ?? "")
        if avatar && !hasAvatarImage && (r["presenter"] as? String ?? "").clean.isEmpty{
            throw Failure(info:"请先在配方中选择主持人照片。")
        }
        if speech || avatar {
            let credentials=try elevenCredentials(speech:speech,interactive:interactive,vault:vault)
            let hasMCP=credentials["_elevenOAuth"] != nil || credentials["_creativeToken"] != nil
            if avatar && !hasMCP{throw Failure(info:"请先登录 ElevenLabs 云端或配置数字人 Creative Token。")}
            if speech && !hasMCP && credentials["_elevenKey"]==nil {
                throw Failure(info:"请先登录 ElevenLabs 云端，或配置配音密钥。")
            }
            result.merge(credentials){_,v in v}
            if speech && (r["voiceModel"] as? String ?? "").clean.isEmpty{
                result["voiceModel"]=credentials["_elevenOAuth"]==nil ? "eleven_multilingual_v2":"eleven_v4"
            }
        }
        return result
    }
    @discardableResult
    static func configure(_ store:RecipeStore,service:String,key:String,writingModel:String?,customApiBase:String?=nil,vault:Vault=Vault())throws -> String{
        guard !store.protectedFile else{throw Failure(info:store.warning)}
        guard let endpoint=address(service,custom:customApiBase) else{
            throw Failure(info:service=="Custom" ? "请输入有效的公开 HTTPS 地址。":"请选择服务商。")
        }
        if let model=writingModel,model.clean.isEmpty{throw Failure(info:"请填写写稿模型 ID。")}
        if key.isEmpty{_ = try vault.read(endpoint)}else{try vault.store(key,endpoint)}
        let before=store.draft
        store.draft.service=service
        store.draft.customApiBase=service=="Custom" ? endpoint:nil
        if let model=writingModel{store.draft.engine="api";store.draft.model=model.clean}
        // Incomplete fields are a normal part of editing. Keep the selection in
        // memory and let the recipe page commit all fields together when ready.
        if let issue=store.validation{
            return "密钥已就绪，"+display(service)+" 已选入草稿。"+issue+"请回频道配方补齐后点击「保存配方」。"
        }
        guard store.save() else{
            store.draft=before
            throw Failure(info:"密钥已就绪，配方未切换。"+store.warning)
        }
        return writingModel == nil ? "服务与密钥已保存，原有写稿引擎保持不变。":"写稿已使用直连。"
    }
}
final class ConnectionForm:ObservableObject {
    @Published private(set) var configured=false
    func refreshKeyStatus(){
        configured=endpoint.map(Direct.credentialSaved) ?? false
    }
    @Published var choice=Direct.names[0]{
        didSet{if oldValue != choice{model="";secret="";note="";refreshKeyStatus()}}
    }
    @Published var customApiBase=""{
        didSet{
            if oldValue != customApiBase {secret="";note="";refreshKeyStatus()}
        }
    }
    var endpoint:String?{Direct.address(choice,custom:customApiBase)}
    @Published var model=""
    @Published var secret=""
    @Published var note=""
    @Published var checking=false
    @Published var deleting=false
    func load(_ store:RecipeStore){
        choice=store.draft.service ?? Direct.names[0]
        customApiBase=store.draft.customApiBase ?? ""
        model=store.draft.engine=="api" ? store.draft.model:""
        secret="";note="";refreshKeyStatus()
    }
    func useKey(_ store:RecipeStore,writing:Bool){
        defer{secret="";refreshKeyStatus()}
        do{note=try Direct.configure(store,service:choice,key:secret,writingModel:writing ? model:nil,customApiBase:customApiBase)}
        catch{note=error.localizedDescription}
    }
}
struct DirectPane:View{
    @ObservedObject var store:RecipeStore
    @StateObject private var form=ConnectionForm()
    private var name:String{form.choice}
    private var address:String{form.endpoint ?? ""}
    private func importMetadata(){
        let picker=NSOpenPanel()
        picker.allowedContentTypes=[.json];picker.allowsMultipleSelection=false
        picker.message="请选择客户端导出的模型目录，只读取当前写稿模型的输入类型。"
        guard picker.runModal() == .OK,let f=picker.url else{return}
        do{
            guard (try f.resourceValues(forKeys:[.fileSizeKey]).fileSize ?? Int.max)<4_000_000 else{throw Direct.Failure(info:"文件过大")}
            let obj=try JSONSerialization.jsonObject(with:Data(contentsOf:f))
            let dict=obj as? JSON
            let list=(obj as? [JSON]) ?? (dict?["data"] as? [JSON]) ?? (dict?["models"] as? [JSON]) ?? [dict ?? [:]]
            guard let row=list.first(where:{$0["id"] as? String==store.draft.model}) else{form.note="未找到当前写稿模型 ID";return}
            probe(row)
        }catch{form.note="请使用包含模型 ID 与输入模态的 JSON。"}
    }
    private func probe(_ meta:JSON?=nil){
        do{
            let live=meta==nil
            let r:JSON
            if let meta{r=["model":store.draft.model,"metadata":meta]}
            else{r=try Direct.prepared(["apiBase":address,"engine":"api","model":form.model.clean],includeMotion:false)}
            form.checking=true
            Portal.submit(["op":"capabilities","recipe":r,"probe":live]){res in
                form.checking=false
                guard let v=res["value"] as? JSON else{form.note=res["error"] as? String ?? "无法读取模型能力";return}
                let desc=(v["vision"] as? Bool).map{$0 ? "支持图片输入":"未提供图片输入"} ?? "图片能力未声明"
                switch v["source"] as? String {
                case "catalog":form.note="服务声明 · "+desc
                case "metadata":form.note="客户端声明 · "+desc
                case "conflict":form.note="模型声明冲突，图片能力未知"
                default:form.note="模型未声明图片输入能力"
                }
            }
        }catch{form.note=error.localizedDescription}
    }
    var body:some View{
        VStack(alignment:.leading,spacing:10){
            HStack{
                Text("写稿与动效直连").font(.headline)
                Spacer()
                Label(form.configured ? "密钥已保存":"未配置密钥",systemImage:form.configured ? "checkmark.circle.fill":"key")
                    .font(.caption).foregroundStyle(form.configured ? Color.green:muted)
            }
            Picker("服务",selection:$form.choice){
                ForEach(Direct.names,id:\.self){Text(Direct.display($0)).tag($0)}
            }
            if name=="Custom"{
                TextField("公开 HTTPS 服务地址，例如 https://api.siliconflow.cn/v1",text:$form.customApiBase)
                    .accessibilityLabel("自定义兼容服务 HTTPS 地址")
                Text(address.isEmpty ? "请填写不含账号、查询参数或片段的公开 HTTPS 地址。":"密钥仅用于 "+address)
                    .font(.caption).foregroundStyle(address.isEmpty ? Color.orange:muted)
                    .fixedSize(horizontal:false,vertical:true)
            }else{Text(address).lineLimit(1).font(.caption).foregroundStyle(muted)}
            HStack(spacing:6){
                TextField("写稿模型 ID · 仅动效使用时可留空",text:$form.model)
                TextModelChoices(model:$form.model,engine:"api",service:name)
            }
            SecureField("API Key · 留空使用已保存的密钥",text:$form.secret)
            HStack{
                Button("仅存服务与密钥"){form.useKey(store,writing:false)}.buttonStyle(.borderedProminent)
                Button("启用写稿"){form.useKey(store,writing:true)}.disabled(form.model.clean.isEmpty)
                Button("检查能力"){probe()}.disabled(form.model.clean.isEmpty || !form.secret.isEmpty).help("先保存密钥，再检查该服务的模型能力")
                Spacer()
                Button("移除"){form.deleting=true}.foregroundStyle(.red).disabled(!form.configured)
            }.disabled(address.isEmpty)
            Text(form.note.isEmpty ? "使用直连时，选题和配方会发给所选服务并可能计费。检查能力仅查询模型信息。" : form.note)
                .font(.caption).foregroundStyle(muted).fixedSize(horizontal:false,vertical:true)
            if !["local","api"].contains(store.draft.engine) {
                Button("从客户端模型目录检查图片能力"){importMetadata()}.disabled(store.draft.model.isEmpty)
            }
        }.disabled(form.checking).onAppear{form.load(store)}
        .alert("移除 "+(name=="Custom" ? address:name)+" 的本机密钥？",isPresented:$form.deleting){
            Button("取消",role:.cancel){}
            Button("移除",role:.destructive){
                do{try Direct.Vault().remove(address);form.refreshKeyStatus();form.secret="";form.note="已从本机钥匙串移除。"}
                catch{form.note=error.localizedDescription}
            }
        }
    }
}

final class MediaAccess:ObservableObject {
    @Published var input=""
    @Published var note=""
    @Published var remove=false
    @Published var exists=false
    func save(_ endpoint:String,changed:()->Void){
        defer{input=""}
        do{try Direct.Vault().store(input,endpoint);exists=true;note="已存入本机钥匙串";changed()}
        catch{note=error.localizedDescription}
    }
}
struct MediaSecret:View{
    let title:String
    let endpoint:String
    let changed:()->Void
    @StateObject private var field=MediaAccess()
    private var vault:Direct.Vault{Direct.Vault()}
    var body:some View{
        VStack(alignment:.leading,spacing:4){
            HStack{
                SecureField(title+(field.exists ? " · 已保存":" · 未配置"),text:$field.input)
                Button("保存"){
                    field.save(endpoint,changed:changed)
                }.disabled(field.input.isEmpty)
                Button("移除"){field.remove=true}.disabled(!field.exists)
            }
            if !field.note.isEmpty{Text(field.note).font(.caption).foregroundStyle(muted)}
        }.onAppear{field.exists=Direct.credentialSaved(endpoint)}
        .alert("移除 "+title+"？",isPresented:$field.remove){
            Button("取消",role:.cancel){}
            Button("移除",role:.destructive){
                do{try vault.remove(endpoint);field.input="";field.exists=false;field.note="已移除";changed()}
                catch{field.note=error.localizedDescription}
            }
        }
    }
}
struct TikHubPanel:View{
    var body:some View{
        VStack(alignment:.leading,spacing:9){
            Text("监控与数据回流 · TikHub").font(.headline)
            MediaSecret(title:"TikHub API Key",endpoint:Direct.tikhubService,changed:{})
            Text("免费订阅无需密钥。TikHub 请求可能计费，请在「管理监控源」设置每日上限。")
                .font(.caption).foregroundStyle(muted)
        }
    }
}
