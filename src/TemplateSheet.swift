import SwiftUI

struct TemplateLock:View {
    @ObservedObject var store:RecipeStore
    var body:some View {
        let locked=store.template.locked
        Button {store.toggleLock()} label:{
            Label(locked ? "已锁定 · 解锁":"锁定模板",systemImage:locked ? "lock.fill":"lock.open")
                .foregroundStyle(locked ? Color(red:0.72,green:0.44,blue:0.03):Color.accentColor)
        }.disabled(!locked && store.templateProblem != nil)
        .help(locked ? "解锁后才能修改模板结构":"锁定文案规则，保留频道音色和画风设置")
    }
}

private final class TemplateWords:ObservableObject {
    @Published var text:String
    init(_ words:[String]){text=words.joined(separator:"，")}
}

struct TemplateSheet:View {
    @ObservedObject var store:RecipeStore
    @Environment(\.dismiss) private var dismiss
    @StateObject private var words:TemplateWords
    init(store:RecipeStore) {
        self.store=store
        _words=StateObject(wrappedValue:TemplateWords(store.template.forbiddenWords))
    }
    private var details:some View {
        Grid(alignment:.leading,horizontalSpacing:14,verticalSpacing:9) {
            GridRow {
                Text("模板名称")
                HStack {
                    TextField("名称",text:$store.template.name).disabled(store.template.origin=="builtin")
                    Text("参考时长")
                    TextField("秒",text:$store.seconds).frame(width:60)
                    Text("秒")
                }
            }
            GridRow {Text("角色口吻");TextField("由谁讲，面对谁，如何表达",text:$store.template.persona,axis:.vertical).lineLimit(1...3)}
            GridRow {Text("叙事节奏");TextField("每镜句长、转折与节奏",text:$store.template.rhythm,axis:.vertical).lineLimit(1...3)}
            GridRow {Text("文案结构");TextField("描述论证顺序",text:$store.outline,axis:.vertical).lineLimit(1...4)}
            GridRow {Text("固定开场");TextField("首句原文，可留空",text:$store.template.fixedOpening,axis:.vertical).lineLimit(1...3)}
            GridRow {Text("固定收尾");TextField("末句原文，可留空",text:$store.template.fixedClosing,axis:.vertical).lineLimit(1...3)}
            GridRow {Text("禁用词")
                TextField("用逗号、顿号或换行分隔",text:Binding(get:{words.text},set:{value in
                    words.text=value
                    let separators=CharacterSet.newlines.union(CharacterSet(charactersIn:",，、;；"))
                    store.template.forbiddenWords=value.components(separatedBy:separators).map(\.clean).filter{!$0.isEmpty}
                }),axis:.vertical).lineLimit(1...4)
            }
        }
    }
    private func move(_ id:String,_ offset:Int){
        guard let index=store.template.blocks.firstIndex(where:{$0.id==id}),
              store.template.blocks.indices.contains(index+offset) else{return}
        store.template.blocks.swapAt(index,index+offset)
    }
    private var structure:some View {
        VStack(alignment:.leading,spacing:10) {
            HStack {
                Text("段落积木").font(.headline)
                Text("按下列顺序分配镜头，手动排镜沿用手选轨道。").font(.caption).foregroundStyle(.secondary)
                Spacer()
                Button {store.template.blocks.append(CopyBlock())} label:{Label("添加段落",systemImage:"plus")}
            }
            if store.template.blocks.isEmpty {
                Text("未添加段落，按文案结构自然拆镜。").foregroundStyle(.secondary).padding(.vertical,12)
            }
            ForEach($store.template.blocks) { $block in
                TemplateBlockRow(block:$block,first:block.id==store.template.blocks.first?.id,
                                 last:block.id==store.template.blocks.last?.id,
                                 move:{ step in move(block.id,step) },remove:{
                    let id=block.id
                    store.template.blocks.removeAll{$0.id==id}
                })
            }
        }
    }
    var body:some View {
        VStack(alignment:.leading,spacing:14) {
            HStack {
                VStack(alignment:.leading,spacing:5) {
                    Text("固定文案").font(.title2.bold())
                    Text(store.channel+"   /   "+store.template.name).foregroundStyle(.secondary).lineLimit(1)
                }
                Spacer()
                TemplateLock(store:store)
                Button("返回配方"){dismiss()}
                Button("保存配方"){
                    if store.save(){dismiss()}
                }.buttonStyle(.borderedProminent).disabled(store.validation != nil)
            }
            Divider()
            ScrollView {
                VStack(alignment:.leading,spacing:18) {
                    details
                    structure
                }.padding(3).disabled(store.template.locked)
            }
            Divider()
            if let issue=store.validation ?? (store.warning.isEmpty ? nil : store.warning) {
                Text(issue).foregroundStyle(.red)
            } else {
                Text(store.template.locked ? "文案结构已锁定。回流只优化措辞，固定首尾句与段落顺序保持不变。":"返回时保留编辑中的草稿。保存配方后，下次启动将沿用当前规则。")
                    .font(.callout).foregroundStyle(.secondary)
            }
        }
        .padding(22).frame(width:730,height:650)
        .textFieldStyle(.roundedBorder).environment(\.colorScheme,.light)
    }
}

private struct TemplateBlockRow:View {
    @Binding var block:CopyBlock
    let first:Bool, last:Bool
    let move:(Int)->Void,remove:()->Void
    var body:some View {
        VStack(alignment:.leading,spacing:7) {
            HStack(spacing:9) {
                Toggle("启用",isOn:$block.enabled).labelsHidden().accessibilityLabel("启用段落")
                TextField("段落名称",text:$block.name)
                Picker("轨道",selection:$block.preferredTrack) {
                    Text("跟随原轨").tag("auto")
                    Text("信息板").tag("card")
                    Text("代码动画").tag("code")
                    Text("AI 视频").tag("video")
                    Text("数字人").tag("avatar")
                }.frame(width:148)
                Stepper("\(block.shots) 镜",value:$block.shots,in:1...240).monospacedDigit().fixedSize()
                Button {move(-1)} label:{Image(systemName:"arrow.up")}.disabled(first).help("上移")
                Button {move(1)} label:{Image(systemName:"arrow.down")}.disabled(last).help("下移")
                Button(role:.destructive,action:remove){Image(systemName:"trash")}.help("移除段落")
            }
            HStack {
                TextField("句式与切入方式",text:$block.pattern,axis:.vertical).lineLimit(1...4)
                TextField("必须包含的要素",text:$block.mustHave,axis:.vertical).lineLimit(1...4)
            }
        }.padding(10).background(Color.indigo.opacity(0.06),in:RoundedRectangle(cornerRadius:10))
    }
}
