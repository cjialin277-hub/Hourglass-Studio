import SwiftUI
import AVKit

struct TrueCanvas:View {
    @ObservedObject var m:ChannelModel
    @ObservedObject private var model:CanvasModel
    init(m:ChannelModel){self.m=m;model=m.canvas}
    private var library:some View {
        Menu {
            ForEach(model.boards.indices,id:\.self){i in
                let entry=model.boards[i]
                let id=entry["id"] as? String ?? ""
                Button {model.open(id)} label:{
                    Label(entry["name"] as? String ?? "画布",systemImage:model.boardId==id ? "checkmark":"square.stack")
                }
            }
        } label:{Label("画布",systemImage:"square.stack")}.fixedSize()
    }
    private var controls:some View {
        HStack(spacing:11){
            Group{
                library
                TextField("画布名称",text:Binding(get:{model.name},set:model.rename))
                    .textFieldStyle(.plain).font(.system(size:16,weight:.semibold))
                    .frame(minWidth:90,maxWidth:220).disabled(model.boardId.isEmpty)
                Button {model.create()}label:{Label("新建",systemImage:"plus")}
            }.disabled(model.busy)
            Spacer(minLength:5)
            if model.dirty || model.saving {
                Button(model.saving ? "保存中…":"立即保存"){model.flush()}.disabled(model.saving)
            }else if !model.boardId.isEmpty{
                Label("已保存",systemImage:"checkmark.circle").foregroundStyle(muted).font(.caption)
            }
            Divider().frame(height:17)
            Text("\(model.readyCount) / \(model.nodes.count) 就绪").font(.system(size:12)).foregroundStyle(muted)
            if model.isRunning {
                ProgressView().controlSize(.small)
                Button(model.cancelling ? "取消中…":"取消生成"){model.cancel()}
                    .disabled(model.cancelling).tint(.red).buttonStyle(.borderedProminent).controlSize(.large)
            }else{
                Button {model.run()} label:{Label("运行待生成节点",systemImage:"play.fill")}
                    .controlSize(.large).buttonStyle(.borderedProminent)
                    .disabled(model.nodes.isEmpty || model.busy)
                    .help("按依赖顺序生成，不会自动合片。VidMuse 和 ElevenLabs 可能计费。")
            }
        }.padding(.horizontal,17).frame(height:58)
    }
    private var packPicker:some View {
        let name=model.availablePacks.first{$0["id"] as? String==model.overridePack}?["name"] as? String
        return Menu {
            Button("跟随频道"){model.overridePack=""}
            Divider()
            ForEach(model.availablePacks.indices,id:\.self){i in
                let item=model.availablePacks[i]
                let key=item["id"] as? String ?? ""
                Button{model.overridePack=key}label:{
                    Label((item["name"] as? String ?? "创作包")+" · "+String(key.suffix(6)),
                          systemImage:key==model.overridePack ? "checkmark":"square.stack")
                }
            }
            Divider()
            Button("刷新创作库"){model.reloadPacks()}
        }label:{
            Label(model.overridePack.isEmpty ? "跟随频道":name ?? "重新选择",systemImage:"swatchpalette")
                .lineLimit(1)
        }.frame(maxWidth:160)
            .help("仅用于这张画布接下来的生成。已就绪的节点保留原样，不修改频道设置。")
    }
    private var palette:some View {
        HStack {
            packPicker
            Divider().frame(height:18)
            ScrollView(.horizontal,showsIndicators:false){
          HStack(spacing:7){
            ForEach(CanvasKind.allCases,id:\.self){kind in
                Button {model.add(kind)} label:{
                    HStack(spacing:5){
                        Image(systemName:kind.icon).foregroundStyle(kind.tint)
                        Text(kind.name).lineLimit(1)
                    }.font(.system(size:12,weight:.medium)).padding(.horizontal,8)
                        .frame(height:28).background(kind.tint.opacity(0.07),in:RoundedRectangle(cornerRadius:7))
                }.buttonStyle(.plain).help("添加"+kind.name)
            }
          }
            }
        }.padding(.horizontal,13).frame(height:48).disabled(model.busy || model.boardId.isEmpty)
    }
    private var hint:some View {
        VStack(alignment:.leading,spacing:16){
            Label("画布操作",systemImage:"cursorarrow.motionlines").font(.headline)
            Text("点击上方卡片类型添加节点。拖动卡片调整位置，拖动空白处平移，双指捏合缩放。")
            Text("从右侧输出端拖到同色输入端，也可在右侧参数栏选择上游。")
            ForEach(CanvasPort.allCases,id:\.self){port in
                Label(port.label,systemImage:"circle.fill").foregroundStyle(port.tint)
            }
            Spacer()
            Text("数字人可连接角色参考、分镜和白棚配音。云端生成可能计费。运行全部节点会跳过已完成、失败和合成节点。").font(.caption).foregroundStyle(muted)
        }.lineSpacing(4).frame(maxWidth:.infinity,alignment:.leading)
    }
    private var foot:some View {
        let message=model.socket != nil ? "选择左侧同色输入端，或点空白取消连线。":
            model.note.isEmpty ? "拖动空白平移   ·   右侧输出连到左侧输入   ·   选中节点可调整顺序或撤线":model.note
        return HStack(spacing:9){
            Image(systemName:"point.3.connected.trianglepath.dotted").foregroundStyle(accent)
            Text(message).lineLimit(1).help(message)
            Spacer(minLength:5)
            Text("\(model.edges.count) 条连线   ·   "+m.recipes.channel).lineLimit(1)
        }.font(.caption).foregroundStyle(muted).padding(.horizontal,16).frame(height:33)
    }
    var body:some View {
        VStack(spacing:0){
            controls
            Divider()
            HStack(spacing:0){
                VStack(spacing:0){palette;Divider();CanvasGraph(model:model)}
                Divider()
                Group{
                    if let row=model.current{CanvasInspector(model:model,store:m.recipes,row:row)}
                    else{hint}
                }.padding(15).frame(width:292)
            }
            Divider()
            foot
        }.panel().clipShape(RoundedRectangle(cornerRadius:17)).foregroundStyle(ink).tint(accent)
            .onAppear{model.attach(m)}.onDisappear{model.flush()}
            .alert("移除这个节点和相关连线？",isPresented:$model.confirmRemoval){
                Button("取消",role:.cancel){}
                Button("移除",role:.destructive){model.remove()}
            }message:{Text("已合成的待审成片会保留。")}
            .sheet(isPresented:$model.viewing){
                VStack(spacing:12){
                    HStack{
                        Text(model.current?.name ?? "素材预览").font(.headline)
                        Spacer()
                        Button("关闭"){model.viewing=false}.keyboardShortcut(.cancelAction)
                    }
                    if let player=model.movie{
                        FilmPlayer(player:player).onAppear{player.play()}.onDisappear{player.pause()}
                    }else if let img=model.image{
                        Image(nsImage:img).resizable().scaledToFit()
                    }
                }.padding(18).frame(width:800,height:530)
            }
    }
}
