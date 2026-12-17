import type { SettingsTabId } from './tabs';

export interface SettingsSearchItem {
  anchorId: string;
  tab: SettingsTabId;
  tabLabel: string;
  title: string;
  desc: string;
  keywords: string;
}

export const SETTINGS_SEARCH_INDEX: SettingsSearchItem[] = [
  {
    anchorId: 'engines-main',
    tab: 'engines',
    tabLabel: '引擎',
    title: '启用引擎与模型权重',
    desc: 'Anime Whisper、Qwen3-ASR、FireRedASR2、Parakeet-TDT 下载与开关',
    keywords: 'whisper qwen firered parakeet asr onnx 模型 权重 下载',
  },
  {
    anchorId: 'engines-vad',
    tab: 'engines',
    tabLabel: '引擎',
    title: '标点恢复与人声分离',
    desc: 'FireRedPunc 标点模型与 Demucs htdemucs 人声分离',
    keywords: 'demucs punc 标点 人声 分离 bgm',
  },
  {
    anchorId: 'appearance-theme',
    tab: 'appearance',
    tabLabel: '外观',
    title: '主题与色板',
    desc: '跟随系统 / 日间 / 夜间，以及晴海钴蓝 / 玫瑰松木 / 暮森 / 暗房琥珀',
    keywords: 'theme dark light cobalt rose everforest amber 主题 色板 深色 浅色',
  },
  {
    anchorId: 'appearance-font',
    tab: 'appearance',
    tabLabel: '外观',
    title: '字幕字体与朗读音色',
    desc: '黑体 / 明朝体切换、TTS 试听音色与语速偏好',
    keywords: 'font sans mincho tts voice 字体 明朝 朗读 音色',
  },
  {
    anchorId: 'ai-direct',
    tab: 'ai',
    tabLabel: 'Agent 与 AI',
    title: '软件内直调与模型列表',
    desc: 'OpenAI 兼容服务地址、API Key、自动拉取可用模型与连接测试',
    keywords: 'openai api key base_url model deepseek models 直调 测试连接',
  },
  {
    anchorId: 'ai-local',
    tab: 'ai',
    tabLabel: 'Agent 与 AI',
    title: '本机 LM Studio 与外部 Agent',
    desc: '本地模型探测、单句判定覆盖与 KikuSub Agent 技能安装',
    keywords: 'lm studio local agent skill cli 技能 本地模型',
  },
  {
    anchorId: 'env-paths',
    tab: 'env',
    tabLabel: '环境与诊断',
    title: '硬件资源与导出目录',
    desc: 'Apple Silicon 芯片内存、模型目录、字幕/成片导出路径',
    keywords: 'ram memory hardware export output models path 内存 目录 路径',
  },
  {
    anchorId: 'env-logs',
    tab: 'env',
    tabLabel: '环境与诊断',
    title: '运行日志与诊断包',
    desc: '查看最近运行日志、清理缓存与导出诊断信息',
    keywords: 'log diagnostics cache 日志 诊断 缓存',
  },
];

export function filterSettingsSearch(query: string): SettingsSearchItem[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  return SETTINGS_SEARCH_INDEX.filter((item) => {
    const hay = `${item.title} ${item.desc} ${item.keywords} ${item.tabLabel}`.toLowerCase();
    return hay.includes(q);
  });
}
