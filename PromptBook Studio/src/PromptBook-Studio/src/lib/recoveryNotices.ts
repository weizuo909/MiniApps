import type {StartupRecoveryInfo} from '../types';

const MISSING_PROJECT='项目文件不存在或已被移动';
const DETAIL_LIMIT=3;

export function summarizeStartupRecovery(items:StartupRecoveryInfo[]):string[]{
  const missing=items.filter(item=>item.error===MISSING_PROJECT);
  const details:string[]=[];

  if(missing.length){
    const withBackups=missing.filter(item=>item.backups.length>0).length;
    const withTemporaryRecovery=missing.filter(item=>item.warnings.length>0).length;
    const recoveryParts:string[]=[];
    if(withBackups)recoveryParts.push(`${withBackups} 个仍有备份`);
    if(withTemporaryRecovery)recoveryParts.push(`${withTemporaryRecovery} 个存在临时恢复信息`);
    details.push(`检测到 ${missing.length} 个历史工程文件已被移动或删除${recoveryParts.length?'，其中'+recoveryParts.join('、'):''}。这些是历史记录，不影响当前工程；可在首页“最近工程”中移除。`);
  }

  for(const item of items){
    if(item.error&&item.error!==MISSING_PROJECT){
      details.push(`启动恢复检查：${item.path} — ${item.error}`);
    }
    details.push(...item.warnings);
  }

  const unique=[...new Set(details)];
  if(unique.length<=DETAIL_LIMIT)return unique;
  return [...unique.slice(0,DETAIL_LIMIT),`另有 ${unique.length-DETAIL_LIMIT} 条恢复诊断未展开，可在日志中查看。`];
}
