import {act} from 'react';
import {createRoot,Root} from 'react-dom/client';
import {afterEach,beforeEach,describe,expect,it} from 'vitest';
import RichEditor,{MarkdownPreview,jsonToMarkdown,markdownToJson} from './RichEditor';
import {TiptapNode} from '../types';
import {placeholders,textOf} from '../lib/workflow';

(globalThis as typeof globalThis&{IS_REACT_ACT_ENVIRONMENT:boolean}).IS_REACT_ACT_ENVIRONMENT=true;

async function settle(ms=0){await new Promise(r=>setTimeout(r,ms))}
// Markdown 编辑器与预览现经 React.lazy 按需加载：轮询等待对应 chunk 挂载完成。
// 注意：轮询必须在 act 之外进行，且每一轮用一个短 act 刷新 React，
// 否则 lazy 的 Promise 虽已解析，更新也无法在外层未结束的 act 回调内提交，测试会自我死锁。
async function until(cond:()=>boolean,msg:string,timeout=10000){
  const start=Date.now();
  while(!cond()){
    if(Date.now()-start>timeout)throw new Error('等待超时: '+msg);
    await act(async()=>{await settle(25)});
  }
}
function docWithText(t:string):TiptapNode{return {type:'doc',content:[{type:'paragraph',content:[{type:'text',text:t}]}]}}

describe('markdown conversion',()=>{
  it('markdown → json → markdown 保留正文与变量占位符',()=>{
    const src='# 角色设定\n\n你是{{角色}}，请回答。\n\n- 要点一\n- 要点二';
    const json=markdownToJson(src);
    expect(json.type).toBe('doc');
    expect(textOf(json)).toContain('{{角色}}');
    expect(placeholders(json)).toContain('角色');
    const md=jsonToMarkdown(json);
    expect(md).toContain('{{角色}}');
    expect(md).toContain('要点一');
    expect(md).toContain('要点二');
  });
  it('加粗等行内标记在 JSON 与 Markdown 间保留',()=>{
    const json=markdownToJson('这是**重点**内容');
    expect(JSON.stringify(json)).toContain('"type":"bold"');
    expect(jsonToMarkdown(json)).toContain('**重点**');
  });
  it('空内容往返安全',()=>{
    const json=markdownToJson('');
    expect(json.type).toBe('doc');
    expect(typeof jsonToMarkdown(json)).toBe('string');
  });
});

describe('RichEditor 富文本/Markdown 双模式',()=>{
  let host:HTMLDivElement;let root:Root;let changes:TiptapNode[];
  beforeEach(async()=>{
    changes=[];
    host=document.createElement('div');document.body.appendChild(host);root=createRoot(host);
    await act(async()=>{root.render(<RichEditor value={docWithText('你好{{名字}}')} onChange={v=>{changes.push(v)}} onSettled={()=>{}}/>);await settle()});
  });
  afterEach(async()=>{await act(async()=>root.unmount());host.remove()});

  it('切换到 Markdown 模式展示源码，占位符不丢失',async()=>{
    const tab=host.querySelector<HTMLButtonElement>('[data-testid="md-mode"]');
    expect(tab).toBeTruthy();
    // 点击在短 act 中完成，随后在 act 外轮询，让 lazy chunk 解析后的更新有机会提交。
    await act(async()=>{tab!.click()});
    await until(()=>!!host.querySelector('textarea'),'Markdown 编辑器异步加载');
    const ta=host.querySelector<HTMLTextAreaElement>('textarea');
    expect(ta).toBeTruthy();
    expect(ta!.value).toContain('你好');
    expect(ta!.value).toContain('{{名字}}');
  },20000);

  it('Markdown 编辑同步回 Tiptap JSON，切回富文本不丢内容',async()=>{
    const tab=host.querySelector<HTMLButtonElement>('[data-testid="md-mode"]')!;
    await act(async()=>{tab.click()});
    await until(()=>!!host.querySelector('textarea'),'Markdown 编辑器异步加载');
    const ta=host.querySelector<HTMLTextAreaElement>('textarea')!;
    await act(async()=>{
      const setter=Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,'value')!.set!;
      setter.call(ta,'# 标题\n\n正文**加粗**{{变量}}');
      ta.dispatchEvent(new Event('input',{bubbles:true}));
      await settle();
    });
    const last=changes[changes.length-1];
    expect(last).toBeTruthy();
    expect(JSON.stringify(last)).toContain('{{变量}}');
    expect(JSON.stringify(last)).toContain('"type":"bold"');
    const richTab=[...host.querySelectorAll('button')].find(b=>b.textContent==='富文本')!;
    await act(async()=>{richTab.click();await settle()});
    expect(host.querySelector('.prose')?.textContent).toContain('标题');
    expect(host.querySelector('.prose')?.textContent).toContain('{{变量}}');
  },20000);
});

describe('MarkdownPreview 输出预览',()=>{
  let host:HTMLDivElement;let root:Root;
  beforeEach(()=>{host=document.createElement('div');document.body.appendChild(host);root=createRoot(host)});
  afterEach(async()=>{await act(async()=>root.unmount());host.remove()});
  it('按 Markdown 语义渲染标题、列表与代码块，且不渲染原始 HTML',async()=>{
    // 初次 render 在短 act 中完成，随后在 act 外轮询等待预览 chunk 挂载。
    await act(async()=>{root.render(<MarkdownPreview source={'# 大标题\n\n- 项目甲\n- 项目乙\n\n```js\nconst a=1\n```\n\n<script>alert(1)</script>'}/>)});
    await until(()=>!!host.querySelector('h1'),'预览异步加载');
    expect(host.querySelector('h1')?.textContent).toContain('大标题');
    const items=[...host.querySelectorAll('li')].map(li=>li.textContent||'');
    expect(items.join('|')).toContain('项目甲');
    expect(host.querySelector('pre code')).toBeTruthy();
    expect(host.querySelector('script')).toBeNull();
    expect(host.textContent).not.toContain('alert(1)');
  },20000);
});

describe('MarkdownPreview 长内容可观察行为',()=>{
  let host:HTMLDivElement;let root:Root;
  beforeEach(()=>{host=document.createElement('div');document.body.appendChild(host);root=createRoot(host)});
  afterEach(async()=>{await act(async()=>root.unmount());host.remove()});
  it('超长无空格内容在预览 DOM 中完整渲染、不截断不丢失',async()=>{
    const longVar='{{'+'很长变量名'.repeat(24)+'}}';
    await act(async()=>{root.render(<MarkdownPreview source={'前缀'+longVar+'后缀'}/>)});
    await until(()=>(host.textContent||'').includes('后缀'),'长内容预览异步加载');
    const preview=host.querySelector('[data-testid="md-preview"]');
    expect(preview).toBeTruthy();
    expect(host.textContent).toContain('前缀');
    expect(host.textContent).toContain('后缀');
    expect(host.textContent).toContain('很长变量名'.repeat(24));
  },20000);
});
