import {readFileSync} from 'node:fs';
import {describe,expect,it} from 'vitest';
const html=readFileSync('delivery-template.html','utf8');
describe('delivery-template.html',()=>{
  it('keeps the rust payload placeholder and a strict csp',()=>{
    expect(html).toContain('__PAYLOAD__');
    expect(html).toContain("default-src 'none'");
    expect(html).toContain("connect-src 'none'");
  });
  it('never uses innerHTML, web storage, network or worker APIs',()=>{
    expect(html).not.toMatch(/innerHTML/);
    expect(html).not.toMatch(/localStorage|sessionStorage|indexedDB|serviceWorker|caches\s*\./i);
    expect(html).not.toMatch(/fetch\s*\(|XMLHttpRequest|WebSocket|EventSource/);
  });
  it('renders tiptap json structurally with createElement and textContent',()=>{
    const payload={metadata:{name:'T'},documents:[{id:'d1',title:'题型A',icon:'📝',rounds:[{id:'r1',title:'第 1 轮',content:{type:'doc',content:[
      {type:'heading',attrs:{level:2},content:[{type:'text',text:'渲染标题'}]},
      {type:'paragraph',content:[{type:'text',text:'加粗文本',marks:[{type:'bold'}]},{type:'text',text:'普通'}]},
      {type:'bulletList',content:[{type:'listItem',content:[{type:'paragraph',content:[{type:'text',text:'列表项'}]}]}]},
      {type:'codeBlock',content:[{type:'text',text:'<b>raw</b>'}]}
    ]}}]}]};
    const body=html.match(/<body>([\s\S]*)<\/body>/);
    expect(body).toBeTruthy();
    document.body.innerHTML=(body as RegExpMatchArray)[1].replace('__PAYLOAD__',JSON.stringify(payload).replace(/</g,'\\u003c'));
    const main=Array.from(document.querySelectorAll('script')).find(s=>s.id!=='payload');
    expect(main).toBeTruthy();
    new Function((main as HTMLScriptElement).textContent||'')();
    const content=document.getElementById('content') as HTMLElement;
    const heads=Array.from(content.querySelectorAll('h2')).map(h=>h.textContent||'');
    expect(heads).toContain('渲染标题');
    expect(content.querySelector('.round-title')?.textContent).toBe('第 1 轮');
    expect(content.querySelector('.card-head')).toBeTruthy();
    expect(content.querySelector('.copy-round')).toBeTruthy();
    expect(Array.from(content.querySelectorAll('button')).some(b=>(b.textContent||'').includes('折叠'))).toBe(false);
    expect(content.querySelector('strong')?.textContent).toBe('加粗文本');
    expect(content.querySelector('li')?.textContent).toBe('列表项');
    expect(content.querySelector('pre code')?.textContent).toBe('<b>raw</b>');
    expect(document.body.textContent||'').not.toContain('[object Object]');
  });
  it('supports mobile-safe copy helpers and color-scheme adaptation',()=>{
    expect(html).toContain('color-scheme');
    expect(html).toContain('prefers-color-scheme:dark');
    expect(html).toContain('isSecureContext');
    expect(html).toContain('execCommand');
    expect(html).toContain('当前题型全部轮次已复制');
    expect(html).toContain('plainDoc');
  });
});
