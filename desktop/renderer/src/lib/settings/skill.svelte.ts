/**
 * 设置页「AI 与技能 → Agent 技能」的状态与动作。
 *
 * 技能是「把随包 skill 装到 ~/.agents/skills/」，与 AI 接口无关（一个走 API、
 * 一个由外部 agent 读文件），所以状态与动作单独一份，不和 aiConfig 混。
 */
import { toast } from '../store.svelte';

export type SkillStateKind =
  | 'not_installed'
  | 'up_to_date'
  | 'outdated'
  | 'customized'
  | 'newer_installed';

export interface SkillInfo {
  targetDir: string;
  installed: boolean;
  upToDate: boolean;
  state?: SkillStateKind;
  changedFiles?: string[];
  updateAvailable?: boolean;
  installedAppVersion?: string;
  appVersion?: string;
  fileCount: number;
  installedAt: number;
  error?: string;
}

export const skillState = $state({
  info: null as SkillInfo | null,
  busy: false,
  loaded: false,
});

export async function loadSkill() {
  try {
    const res = await window.kikusub?.skill?.status?.();
    skillState.info = res ? (res as SkillInfo) : null;
  } catch {
    skillState.info = null;
  } finally {
    skillState.loaded = true;
  }
}

export async function installSkill(
  paths: { output_dir: string; export_dir: string },
  opts?: { force?: boolean },
) {
  if (skillState.busy) return null;
  skillState.busy = true;
  try {
    const res = await window.kikusub.skill.install(paths, opts);
    if (res?.needsConfirm) {
      return res;
    }
    if (!res?.ok) {
      toast(res?.error || '技能配置失败', 'error');
      return res;
    }
    // 安装接口不回 installedAt：重新拉一次 status 才是完整状态
    await loadSkill();
    if (res.backupPath) {
      toast('已恢复随包技能（旧版已备份）');
    } else {
      toast(`已配置到 ${res.targetDir}`);
    }
    return res;
  } catch (err) {
    toast((err as Error).message, 'error');
    return null;
  } finally {
    skillState.busy = false;
  }
}

export type SkillStatusLabel = '已配置' | '有新版' | '已自定义' | '本机较新' | '未配置';

export function skillStatusLabel(info: SkillInfo | null): SkillStatusLabel {
  if (!info) return '未配置';
  switch (info.state) {
    case 'not_installed':
      return '未配置';
    case 'up_to_date':
      return '已配置';
    case 'outdated':
      return '有新版';
    case 'customized':
      return '已自定义';
    case 'newer_installed':
      return '本机较新';
    default:
      if (!info.installed) return '未配置';
      return info.upToDate ? '已配置' : '有新版';
  }
}

export function skillStatusOk(info: SkillInfo | null): boolean {
  if (!info) return false;
  if (info.state) {
    return (
      info.state === 'up_to_date' ||
      info.state === 'customized' ||
      info.state === 'newer_installed'
    );
  }
  return Boolean(info.installed && info.upToDate);
}

export function skillNeedsUpdate(info: SkillInfo | null): boolean {
  if (!info) return false;
  if (info.state) {
    return info.state === 'not_installed' || info.state === 'outdated';
  }
  return !info.installed || !info.upToDate;
}

export function skillIsProtected(info: SkillInfo | null): boolean {
  return info?.state === 'customized' || info?.state === 'newer_installed';
}
