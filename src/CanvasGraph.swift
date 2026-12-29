import SwiftUI

private struct CanvasNodeCard:View {
    @ObservedObject var model:CanvasModel
    let row:CanvasNode
    var active:Bool {model.selected==row.id}
    var moving:Bool {model.running==row.id || row.state=="running"}
    var tint:Color {row.kind.tint}
    var ready:Bool {row.state=="ready"}
    var failed:Bool {row.state=="failed"}
    var status:Color {moving ? accent:failed ? .red:ready ? Color(red:0,green:0.54,blue:0.41):muted}
    var local:Bool {row.kind == .stage}
    var body:some View {
        ZStack {
            VStack(spacing:7) {
                HStack(spacing:7){
                    Image(systemName:row.kind.icon).foregroundStyle(tint)
                    Text(row.name).lineLimit(1).font(.system(size:14,weight:.semibold))
                    Spacer(minLength:0)
                    Circle().fill(status).frame(width:8,height:8)
                }.frame(height:20)
                ZStack {
                    RoundedRectangle(cornerRadius:7).fill(tint.opacity(0.08))
                    if let img=model.thumb(row) {
                        Color.clear.overlay(Image(nsImage:img).resizable().scaledToFill())
                    }else{
                        VStack(alignment:.leading,spacing:5){
                            Text(row.kind.name+(row.text("shot").isEmpty ? "":"  ·  "+row.text("shot")))
                                .foregroundStyle(tint).font(.system(size:12,weight:.semibold))
                            Text(row.title.isEmpty ? "点选卡片编辑参数":row.title)
                                .lineLimit(3).font(.system(size:12)).foregroundStyle(ink)
                        }.frame(maxWidth:.infinity,alignment:.leading).padding(9)
                    }
                }.clipShape(RoundedRectangle(cornerRadius:7))
                HStack(spacing:5){
                    Text(moving ? "生成中…":failed ? row.text("error"):ready ? "已就绪":"待生成")
                        .lineLimit(1).foregroundStyle(status).font(.system(size:12,weight:.medium))
                    Spacer(minLength:38)
                }.frame(height:19)
            }.padding(11).contentShape(Rectangle())
                .onTapGesture {model.pick(row.id)}
                .gesture(DragGesture(minimumDistance:3,coordinateSpace:.named("oryn.graph"))
                    .onChanged{model.drag(row,$0.translation)}.onEnded{_ in model.endDrag()})
            VStack {
                Spacer()
                HStack(spacing:6){
                    Spacer()
                    if ready && row.kind != .script {
                        Button{model.pick(row.id);model.preview(row)}label:{
                            Image(systemName:row.kind.outputs.contains(.image) ? "arrow.up.left.and.arrow.down.right":"play.fill")
                                .frame(width:23,height:23).background(tint.opacity(0.09),in:Circle())
                        }.help("预览素材")
                    }else if !moving{
                        Button{model.run(row.id)}label:{Image(systemName:failed ? "arrow.clockwise":"bolt.fill")
                            .frame(width:23,height:23).background(tint.opacity(0.09),in:Circle())}
                            .disabled(model.busy).help(failed ? "重试":"运行此节点")
                    }
                }.buttonStyle(.plain).foregroundStyle(tint)
            }.padding(9)
        }.frame(width:CanvasNode.width,height:CanvasNode.height)
            .background(.white,in:RoundedRectangle(cornerRadius:13))
            .overlay(RoundedRectangle(cornerRadius:13).stroke(active ? accent:rule,lineWidth:active ? 2.2:1.1))
            .shadow(color:ink.opacity(active ? 0.12:0.065),radius:5,y:2)
            .foregroundStyle(ink)
    }
}

struct CanvasGraph:View {
    @ObservedObject var model:CanvasModel
    private func wire(_ from:CGPoint,_ to:CGPoint,_ port:CanvasPort,_ context:inout GraphicsContext,_ strong:Bool) {
        let curve=max(36,abs(to.x-from.x)*0.5)
        var path=Path()
        path.move(to:from)
        path.addCurve(to:to,control1:CGPoint(x:from.x+curve,y:from.y),control2:CGPoint(x:to.x-curve,y:to.y))
        context.stroke(path,with:.color(.white.opacity(0.95)),lineWidth:strong ? 5:4)
        context.stroke(path,with:.color(port.tint.opacity(strong ? 1:0.64)),lineWidth:strong ? 2.8:1.8)
    }
    private var background:some View {
        Canvas{ctx,size in
            let step=max(11,24*model.zoom)
            var dots=Path()
            for x in stride(from:model.pan.x.truncatingRemainder(dividingBy:step),to:size.width,by:step) {
                for y in stride(from:model.pan.y.truncatingRemainder(dividingBy:step),to:size.height,by:step){
                    dots.addEllipse(in:CGRect(x:x,y:y,width:1.65,height:1.65))
                }
            }
            ctx.fill(dots,with:.color(muted.opacity(0.23)))
            let byId=Dictionary(uniqueKeysWithValues:model.nodes.map{($0.id,$0)})
            for e in model.edges {
                guard let a=byId[e.from],let b=byId[e.to] else{continue}
                let from=model.screen(a.port(e.port,out:true)),to=model.screen(b.port(e.port,out:false))
                wire(from,to,e.port,&ctx,model.selected==a.id || model.selected==b.id)
            }
            if let out=model.socket,let target=model.pointer,let row=byId[out.node]{
                wire(model.screen(row.port(out.port,out:true)),target,out.port,&ctx,true)
            }
        }.background(Color(red:0.966,green:0.974,blue:0.988)).contentShape(Rectangle())
            .onTapGesture{model.pick("");model.note=""}
            .gesture(DragGesture(minimumDistance:2).onChanged{model.shift($0.translation)}.onEnded{_ in model.endShift()})
    }
    private func dot(_ port:CanvasPort,_ hot:Bool)->some View {
        Circle().fill(port.tint)
            .frame(width:hot ? 15:11,height:hot ? 15:11)
            .overlay(Circle().stroke(.white,lineWidth:2))
            .shadow(color:port.tint.opacity(0.24),radius:2)
            .frame(width:24,height:24).contentShape(Circle())
    }
    private func sockets(_ row:CanvasNode)->some View {
        Group {
            ForEach(row.kind.outputs,id:\.self){port in
                dot(port,model.socket==CanvasSocket(node:row.id,port:port))
                    .gesture(DragGesture(minimumDistance:0,coordinateSpace:.named("oryn.graph"))
                        .onChanged{model.socketStart(row,port,$0.location)}.onEnded{model.socketEnd($0.location)})
                    .help("输出"+port.label+" · 拖到目标节点左侧").accessibilityLabel("输出"+port.label)
                    .position(model.screen(row.port(port,out:true)))
            }
            ForEach(row.kind.inputs,id:\.self){port in
                Button{model.input(row,port)}label:{dot(port,model.socket?.port==port)}
                    .buttonStyle(.plain).help("输入"+port.label).accessibilityLabel("输入"+port.label)
                    .position(model.screen(row.port(port,out:false)))
            }
        }
    }
    private var controls:some View {
        HStack(spacing:10){
            Button{model.magnify(0.8)}label:{Image(systemName:"minus")}.help("缩小")
            Text(String(format:"%.0f%%",model.zoom*100)).monospacedDigit().frame(width:45)
            Button{model.magnify(1.25)}label:{Image(systemName:"plus")}.help("放大")
            Divider().frame(height:15)
            Button{model.fit()}label:{Image(systemName:"viewfinder")}.help("适应窗口")
            Button{model.arrange()}label:{Label("整理",systemImage:"rectangle.3.group")}.help("按依赖层级排列")
        }.buttonStyle(.plain).font(.system(size:12,weight:.medium)).disabled(model.busy)
            .padding(.horizontal,12).frame(height:31).background(.white,in:Capsule())
            .overlay(Capsule().stroke(rule)).shadow(color:ink.opacity(0.06),radius:3,y:1)
    }
    var body:some View {
        GeometryReader{geo in
            ZStack {
                background
                if model.nodes.isEmpty {
                    VStack(spacing:12){
                        Image(systemName:"point.3.connected.trianglepath.dotted").font(.system(size:38)).foregroundStyle(accent)
                        Text(model.busy ? "正在打开画布…":"从上方添加第一张卡片").font(.title3.bold())
                        Text("从卡片右侧拖到下游左侧，连接同色端口。").foregroundStyle(muted)
                    }.allowsHitTesting(false)
                }
                ForEach(model.nodes){node in
                    CanvasNodeCard(model:model,row:node)
                        .scaleEffect(model.zoom).position(model.screen(node.center))
                        .zIndex(model.selected==node.id ? 2:1)
                    sockets(node).zIndex(3)
                }
            }.frame(width:geo.size.width,height:geo.size.height).clipped().coordinateSpace(name:"oryn.graph")
                .simultaneousGesture(MagnificationGesture().onChanged{model.magnify($0,continuous:true)}.onEnded{_ in model.endScale()})
                .overlay(alignment:.bottomLeading){controls.padding(10)}
                .onAppear{model.viewport=geo.size}
                .onChange(of:geo.size){_,size in model.viewport=size}
        }
    }
}
