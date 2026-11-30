import {act} from 'react';
import {createRoot,Root} from 'react-dom/client';
import {afterEach,beforeEach,describe,expect,it,vi} from 'vitest';
import {emptyProject} from './types';

(globalThis as typeof globalThis&{IS_REACT_ACT_ENVIRONMENT:boolean}).IS_REACT_ACT_ENVIRONMENT=true;

const backendMocks=vi.hoisted(()=>({
  getRecentProjects:vi.fn(async()=>[]),
  startupRecoveryScan:vi.fn(async()=>[]),
  createProject:vi.fn(async(_path:string,_name:string,_overwriteExisting:boolean):Promise<unknown>=>{throw new Error('原工程无法安全备份，已保留原文件')}),
  takePendingOpenPath:vi.fn(async()=>null)
}));

vi.mock('./backend/demo',()=>({demoBackend:backendMocks}));

import App from './App';

function button(text:string):HTMLButtonElement{
  const match=[...document.querySelectorAll('button')].find(node=>node.textContent?.trim()===text);
  if(!match)throw new Error(`找不到按钮：${text}`);
  return match as HTMLButtonElement;
}

function themeToggle():HTMLButtonElement{
  const match=document.querySelector<HTMLButtonElement>('[data-testid="theme-toggle"]');
  if(!match)throw new Error('找不到主题切换按钮');
  return match;
}

async function settle(){
  await new Promise(resolve=>setTimeout(resolve,0));
}

describe('new project creation',()=>{
  let host:HTMLDivElement;
  let root:Root;

  beforeEach(async()=>{
    vi.clearAllMocks();
    backendMocks.getRecentProjects.mockResolvedValue([]);
    backendMocks.startupRecoveryScan.mockResolvedValue([]);
    backendMocks.createProject.mockRejectedValue(new Error('原工程无法安全备份，已保留原文件'));
    vi.spyOn(window,'prompt').mockReturnValue('C:\\已有工程.promptbook');
    host=document.createElement('div');
    document.body.appendChild(host);
    root=createRoot(host);
    await act(async()=>{root.render(<App/>);await settle()});
  });

  afterEach(async()=>{
    await act(async()=>root.unmount());
    host.remove();
    delete document.documentElement.dataset.theme;
    vi.restoreAllMocks();
  });

  it('shows a safety error when an existing target cannot be backed up',async()=>{
    await act(async()=>{button('新建工程').click();await settle()});
    await act(async()=>{button('选择保存位置').click();await settle()});
    expect(vi.mocked(window.prompt).mock.calls[0]?.[1]).toMatch(/^PromptBooks\/新提示词工程_\d{8}-\d{6}\.promptbook$/);
    expect(document.body.textContent).toContain('新建失败：原工程无法安全备份，已保留原文件');
  });

  it('confirms overwrite at the backend boundary and enters the replacement project',async()=>{
    backendMocks.createProject.mockResolvedValueOnce({
      path:'C:\\新工程.promptbook',
      fingerprint:'new-project-fingerprint',
      project:emptyProject('可进入的新工程'),
      warnings:[]
    });
    await act(async()=>{button('新建工程').click();await settle()});
    await act(async()=>{button('选择保存位置').click();await settle()});
    expect(backendMocks.createProject).toHaveBeenCalledWith('C:\\已有工程.promptbook','新提示词工程',true);
    expect(document.body.textContent).toContain('工程：可进入的新工程');
    expect(document.body.textContent).toContain('第 1 轮');
    expect(document.body.textContent).not.toContain('新建工程打开工程导入旧版 HTML');
  });

  it('默认跟随系统，并在亮色、暗色、跟随系统之间循环',async()=>{
    expect(document.documentElement.dataset.theme).toBe('system');
    expect(themeToggle().textContent).toContain('跟随系统');
    await act(async()=>{themeToggle().click();await settle()});
    expect(document.documentElement.dataset.theme).toBe('light');
    expect(themeToggle().textContent).toContain('亮色');
    await act(async()=>{themeToggle().click();await settle()});
    expect(document.documentElement.dataset.theme).toBe('dark');
    expect(themeToggle().textContent).toContain('暗色');
    await act(async()=>{themeToggle().click();await settle()});
    expect(document.documentElement.dataset.theme).toBe('system');
    expect(themeToggle().textContent).toContain('跟随系统');
  });

  it('运行模式提供两条可用键盘微调的三栏分割线',async()=>{
    backendMocks.createProject.mockResolvedValueOnce({
      path:'C:\\新工程.promptbook',
      fingerprint:'layout-project-fingerprint',
      project:emptyProject('布局工程'),
      warnings:[]
    });
    await act(async()=>{button('新建工程').click();await settle()});
    await act(async()=>{button('选择保存位置').click();await settle()});
    await act(async()=>{button('运行').click();await settle()});
    const first=document.querySelector<HTMLDivElement>('[aria-label="调整轮次进度和基本信息的宽度"]');
    const second=document.querySelector<HTMLDivElement>('[aria-label="调整基本信息和输出预览的宽度"]');
    expect(first).not.toBeNull();
    expect(second).not.toBeNull();
    const before=first?.getAttribute('aria-valuenow');
    await act(async()=>{first?.dispatchEvent(new KeyboardEvent('keydown',{key:'ArrowRight',bubbles:true}));await settle()});
    expect(first?.getAttribute('aria-valuenow')).not.toBe(before);
  });

  it('项目操作集中在索引标题栏并跟随当前选择',async()=>{
    backendMocks.createProject.mockResolvedValueOnce({
      path:'C:\\新工程.promptbook',
      fingerprint:'project-actions-fingerprint',
      project:emptyProject('操作栏工程'),
      warnings:[]
    });
    await act(async()=>{button('新建工程').click();await settle()});
    await act(async()=>{button('选择保存位置').click();await settle()});
    expect(document.querySelector('.catops')).toBeNull();
    expect(document.querySelector('[aria-label^="编辑当前项目"]')).not.toBeNull();
    expect(document.querySelector('[aria-label^="复制当前项目"]')).not.toBeNull();
    expect(document.querySelector('[aria-label^="删除当前项目"]')).not.toBeNull();
    await act(async()=>{button('运行').click();await settle()});
    expect(document.querySelector('[aria-label="当前项目操作"]')).not.toBeNull();
  });
});
