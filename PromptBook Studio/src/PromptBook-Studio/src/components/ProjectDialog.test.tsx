import {act,useState} from 'react';
import {createRoot,Root} from 'react-dom/client';
import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest';
import ProjectDialog,{ProjectDialogValue} from './ProjectDialog';

(globalThis as typeof globalThis&{IS_REACT_ACT_ENVIRONMENT:boolean}).IS_REACT_ACT_ENVIRONMENT=true;
const initial:ProjectDialogValue={mode:'create',id:'new',groupId:'group',title:'',icon:'📝'};
function input(element:HTMLInputElement,value:string){const setter=Object.getOwnPropertyDescriptor(HTMLInputElement.prototype,'value')!.set!;setter.call(element,value);element.dispatchEvent(new Event('input',{bubbles:true}))}

describe('ProjectDialog',()=>{
  let host:HTMLDivElement;let root:Root;const confirm=vi.fn(),cancel=vi.fn();
  beforeEach(async()=>{confirm.mockReset();cancel.mockReset();host=document.createElement('div');document.body.appendChild(host);root=createRoot(host);function Harness(){const [value,setValue]=useState(initial);return <ProjectDialog value={value} onChange={setValue} onCancel={cancel} onConfirm={confirm}/>}await act(async()=>root.render(<Harness/>))});
  afterEach(async()=>{await act(async()=>root.unmount());host.remove()});

  it('requires a name and chooses a built-in Emoji immediately',async()=>{const save=[...host.querySelectorAll('button')].find(button=>button.textContent==='创建项目') as HTMLButtonElement;expect(save.disabled).toBe(true);const name=host.querySelector<HTMLInputElement>('input[placeholder="输入项目名称"]')!;await act(async()=>input(name,'发布计划'));expect(save.disabled).toBe(false);await act(async()=>host.querySelector<HTMLButtonElement>('[aria-label^="选择项目图标"]')!.click());await act(async()=>host.querySelector<HTMLButtonElement>('[aria-label="选择图标 🚀"]')!.click());expect(host.querySelector('[aria-label="选择项目 Emoji"]')).toBeNull();expect(host.querySelector('[aria-label*="当前为 🚀"]')).not.toBeNull();await act(async()=>save.click());expect(confirm).toHaveBeenCalledOnce()});

  it('accepts one ZWJ Emoji and rejects plain text or multiple Emoji',async()=>{await act(async()=>host.querySelector<HTMLButtonElement>('[aria-label^="选择项目图标"]')!.click());const custom=host.querySelector<HTMLInputElement>('input[placeholder="粘贴一个 Emoji"]')!;const use=[...host.querySelectorAll('button')].find(button=>button.textContent==='使用') as HTMLButtonElement;await act(async()=>input(custom,'项目'));expect(use.disabled).toBe(true);expect(host.textContent).toContain('不能使用文字或多个图标');await act(async()=>input(custom,'🚀🎉'));expect(use.disabled).toBe(true);await act(async()=>input(custom,'👩‍💻'));expect(use.disabled).toBe(false);await act(async()=>use.click());expect(host.querySelector('[aria-label*="当前为 👩‍💻"]')).not.toBeNull()});

  it('cancel closes without confirming',async()=>{const cancelButton=[...host.querySelectorAll('button')].find(button=>button.textContent==='取消')!;await act(async()=>cancelButton.click());expect(cancel).toHaveBeenCalledOnce();expect(confirm).not.toHaveBeenCalled()});
});
