import {EditorContent,useEditor} from '@tiptap/react';
import {Editor} from '@tiptap/core';
import StarterKit from '@tiptap/starter-kit';
import {Markdown} from 'tiptap-markdown';
import {Suspense,lazy,useEffect,useRef,useState} from 'react';
import {emptyDoc,TiptapNode} from '../types';
import {isTiptapDoc} from '../lib/schema';
function coerce(v:TiptapNode|null|undefined):TiptapNode{return isTiptapDoc(v)?v:emptyDoc()}

export function buildExtensions(){
  return [
    StarterKit.configure({heading:{levels:[2,3]},horizontalRule:false,codeBlock:{HTMLAttributes:{class:'code'}}}),
    Markdown.configure({html:false,tightLists:true,breaks:true,transformPastedText:true,transformCopiedText:true})
  ];
}

let converter:Editor|null=null;
function getConverter():Editor{
  if(!converter)converter=new Editor({extensions:buildExtensions(),content:''});
  return converter;
}
export function jsonToMarkdown(json:TiptapNode|null|undefined):string{
  const e=getConverter();
  e.commands.setContent(isTiptapDoc(json)?json:emptyDoc(),false);
  const storage=e.storage as {markdown?:{getMarkdown?:()=>string}};
  const md=storage.markdown?.getMarkdown?.();
  return typeof md==='string'?md:'';
}
export function markdownToJson(md:string):TiptapNode{
  const e=getConverter();
  e.commands.setContent(md||'',false);
  return coerce(e.getJSON() as TiptapNode);
}

export type ColorMode='light'|'dark';
export function effectiveColorMode():ColorMode{
  if(typeof document==='undefined')return 'light';
  const t=document.documentElement.dataset.theme;
  if(t==='dark')return 'dark';
  if(t==='light')return 'light';
  if(typeof window!=='undefined'&&typeof window.matchMedia==='function'&&window.matchMedia('(prefers-color-scheme: dark)').matches)return 'dark';
  return 'light';
}
export function useEffectiveColorMode():ColorMode{
  const [mode,setMode]=useState<ColorMode>(()=>effectiveColorMode());
  useEffect(()=>{
    if(typeof document==='undefined')return;
    const update=()=>setMode(effectiveColorMode());
    const mq=typeof window!=='undefined'&&typeof window.matchMedia==='function'?window.matchMedia('(prefers-color-scheme: dark)'):null;
    let obs:MutationObserver|null=null;
    if(typeof MutationObserver!=='undefined'){obs=new MutationObserver(update);obs.observe(document.documentElement,{attributes:true,attributeFilter:['data-theme']})}
    if(mq&&typeof mq.addEventListener==='function')mq.addEventListener('change',update);
    return()=>{if(obs)obs.disconnect();if(mq&&typeof mq.removeEventListener==='function')mq.removeEventListener('change',update)};
  },[]);
  return mode;
}

// Markdown 源码编辑器与安全预览为重量级依赖，经 React.lazy 动态引入：
// 仅在用户切换到 Markdown 模式或运行预览真正挂载时才请求对应 chunk。
const LazyMarkdownEditor=lazy(()=>import('./MarkdownSurfaces').then(m=>({default:m.MarkdownEditorSurface})));
const LazyMarkdownPreview=lazy(()=>import('./MarkdownSurfaces').then(m=>({default:m.MarkdownPreviewSurface})));

function SurfaceFallback({label,height}:{label:string;height?:number}){
  return (
    <div role="status" aria-live="polite" style={{minHeight:height??140,display:'flex',alignItems:'center',justifyContent:'center',color:'var(--ink-50)',fontSize:13,padding:'12px 16px'}}>
      {label}
    </div>
  );
}

export function MarkdownPreview({source}:{source:string}){
  const colorMode=useEffectiveColorMode();
  return (
    <div className="mdpreview" data-color-mode={colorMode} data-testid="md-preview">
      <Suspense fallback={<SurfaceFallback label="正在加载预览…"/>}>
        <LazyMarkdownPreview source={source}/>
      </Suspense>
    </div>
  );
}

type EditMode='rich'|'md';
export default function RichEditor({value,onChange,onSettled}:{value:TiptapNode;onChange:(v:TiptapNode)=>void;onSettled:(v:TiptapNode)=>void}){
  const [,setTick]=useState(0);
  const [mode,setMode]=useState<EditMode>('rich');
  const [md,setMd]=useState('');
  const colorMode=useEffectiveColorMode();
  const changeRef=useRef(onChange);const settledRef=useRef(onSettled);const settleTimer=useRef<ReturnType<typeof setTimeout>|null>(null);const latest=useRef<TiptapNode>(coerce(value));const modeRef=useRef<EditMode>('rich');
  changeRef.current=onChange;settledRef.current=onSettled;modeRef.current=mode;
  const scheduleSettle=()=>{if(settleTimer.current)clearTimeout(settleTimer.current);settleTimer.current=setTimeout(()=>{settleTimer.current=null;settledRef.current(latest.current)},700)};
  const editor=useEditor({
    extensions:buildExtensions(),
    content:coerce(value),
    editorProps:{attributes:{class:'prose','aria-label':'提示词正文'}},
    onUpdate:({editor})=>{const json=editor.getJSON() as TiptapNode;latest.current=json;changeRef.current(json);scheduleSettle()},
    onTransaction:()=>setTick(t=>t+1)
  });
  useEffect(()=>{
    const next=coerce(value);
    if(JSON.stringify(next)===JSON.stringify(latest.current))return;
    latest.current=next;
    if(editor)editor.commands.setContent(next,false);
    if(modeRef.current==='md')setMd(jsonToMarkdown(next));
  },[value,editor]);
  useEffect(()=>()=>{if(settleTimer.current)clearTimeout(settleTimer.current)},[]);
  function switchMode(next:EditMode){
    if(next===modeRef.current)return;
    if(next==='md'){
      const json=editor?coerce(editor.getJSON() as TiptapNode):latest.current;
      latest.current=json;
      setMd(jsonToMarkdown(json));
      setMode('md');
    }else{
      let json:TiptapNode;
      try{json=markdownToJson(md)}catch{json=latest.current}
      latest.current=json;
      changeRef.current(json);
      settledRef.current(json);
      if(editor)editor.commands.setContent(json,false);
      setMode('rich');
    }
  }
  function onMdChange(v?:string){
    const s=v??'';setMd(s);
    let json:TiptapNode;
    try{json=markdownToJson(s)}catch{return}
    latest.current=json;
    changeRef.current(json);
    scheduleSettle();
  }
  const btn=(label:string,active:boolean,fn:()=>void)=>(
    <button type="button" aria-pressed={active} title={label} className={active?'fmt on':'fmt'} onClick={fn}>{label}</button>
  );
  return (
    <div className="editorwrap">
      <div className="toolbar" role="toolbar" aria-label="格式">
        <span className="editmodes" role="tablist" aria-label="编辑模式">
          <button type="button" role="tab" aria-selected={mode==='rich'} className={mode==='rich'?'fmt on':'fmt'} onClick={()=>switchMode('rich')}>富文本</button>
          <button type="button" role="tab" aria-selected={mode==='md'} className={mode==='md'?'fmt on':'fmt'} data-testid="md-mode" onClick={()=>switchMode('md')}>Markdown</button>
        </span>
        {mode==='rich'&&<>
          <span className="tsep" aria-hidden="true"/>
          {btn('加粗',!!editor?.isActive('bold'),()=>editor?.chain().focus().toggleBold().run())}
          {btn('斜体',!!editor?.isActive('italic'),()=>editor?.chain().focus().toggleItalic().run())}
          <span className="tsep" aria-hidden="true"/>
          {btn('标题',!!editor?.isActive('heading',{level:2}),()=>editor?.chain().focus().toggleHeading({level:2}).run())}
          {btn('列表',!!editor?.isActive('bulletList'),()=>editor?.chain().focus().toggleBulletList().run())}
          {btn('引用',!!editor?.isActive('blockquote'),()=>editor?.chain().focus().toggleBlockquote().run())}
          {btn('代码块',!!editor?.isActive('codeBlock'),()=>editor?.chain().focus().toggleCodeBlock().run())}
        </>}
      </div>
      {mode==='rich'?<EditorContent editor={editor}/>:(
        <div className="mdedit" data-color-mode={colorMode} data-testid="md-editor">
          <Suspense fallback={<SurfaceFallback label="正在加载 Markdown 编辑器…" height={420}/>}>
            <LazyMarkdownEditor value={md} onChange={onMdChange}/>
          </Suspense>
        </div>
      )}
    </div>
  );
}
