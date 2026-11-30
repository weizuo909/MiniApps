import {describe,expect,it} from 'vitest';
import type {StartupRecoveryInfo} from '../types';
import {summarizeStartupRecovery} from './recoveryNotices';

function missingProject(index:number):StartupRecoveryInfo{
  return {
    path:`C:\\旧工程\\old-${index}.promptbook`,
    projectReadable:false,
    warnings:[],
    backups:[{
      path:`C:\\backups\\old-${index}.bak`,
      fileName:`old-${index}.bak`,
      createdAt:'2026-08-20T00:00:00Z',
      size:128
    }],
    error:'项目文件不存在或已被移动'
  };
}

describe('startup recovery notices',()=>{
  it('summarizes many moved projects into one non-blocking notice',()=>{
    const notices=summarizeStartupRecovery(Array.from({length:10},(_,index)=>missingProject(index)));
    expect(notices).toHaveLength(1);
    expect(notices[0]).toContain('10 个历史工程');
    expect(notices[0]).toContain('10 个仍有备份');
    expect(notices[0]).toContain('不影响当前工程');
    expect(notices[0]).not.toContain('old-0.promptbook');
  });

  it('caps detailed recovery diagnostics instead of filling the editor',()=>{
    const items=Array.from({length:5},(_,index):StartupRecoveryInfo=>({
      path:`C:\\损坏工程\\broken-${index}.promptbook`,
      projectReadable:false,
      warnings:[],
      backups:[],
      error:`读取错误 ${index}`
    }));
    const notices=summarizeStartupRecovery(items);
    expect(notices).toHaveLength(4);
    expect(notices[3]).toBe('另有 2 条恢复诊断未展开，可在日志中查看。');
  });
});
