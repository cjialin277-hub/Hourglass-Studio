import Foundation
import JavaScriptCore
let js=JSContext()!
js.exceptionHandler = { _, e in print(e?.toString() ?? "failed");exit(2)}
let content=try String(contentsOfFile:CommandLine.arguments[1]+"/Contents/Resources/looks/orynStageKit22.mjs",encoding:.utf8)
let code=content.replacingOccurrences(of:"export function ",with:"function ").replacingOccurrences(of:"  const colors = Object.freeze",with:"  return {base, brightInk,brightGold,brightCyan,drift,cameraPush,titleScale}; const colors = Object.freeze")
let begin = """
var document = {createElement: () => ({getContext: () => ({})}) }
"""
let test = """
let rand=3487,min=22,minColor=22
const luminance=x=>[16,8,0].reduce((v,shift,i)=>{
  const chan=(parseInt(x.slice(1),16)>>shift&255)/255;
  return v+[.2126,.7152,.0722][i]*(chan<.04045 ? chan/12.92 : ((chan+.055)/1.055)**2.4);
},0)
function ratio(a,b){
 const l=luminance(a)+.05,r=luminance(b)+.05
 return Math.max(l/r,r/l)
}
function color(){rand=(Math.imul(rand,1664525)+1013904223)>>>0;return '#'+(rand>>>8).toString(16).padStart(6,'0')}
for(let i=0;i<4096;i++){
 const b = i<256?'#'+i.toString(16).padStart(2,'0').repeat(3):color()
 const c = stageV22({width:1920,height:1080,seed:1,customTheme:{palette:{base:b,ink:i%2?b:color(),aux:b,accent:i%4?color():'bad'},typography:{titleScale:42},motion:{pulse:-9,drift:[1293,-939]}}})
 if(c.titleScale!==1.25||c.cameraPush!==.005||c.drift[0]!==48||c.drift[1]!==-48) throw Error('clamp')
 min=Math.min(min,ratio(c.base,c.brightInk))
 minColor=Math.min(minColor,ratio(c.base,c.brightGold),ratio(c.base,c.brightCyan))
}
if(!(min>=7 && minColor>=3))throw Error('contrast')
JSON.stringify({cases:4096,min,minColor})
"""
print(js.evaluateScript(begin+"\n"+code+"\n"+test)!.toString()!)
