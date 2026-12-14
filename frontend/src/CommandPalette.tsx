import * as Dialog from "@radix-ui/react-dialog";
import { Command } from "cmdk";
import {
  Bookmark as BookmarkIcon,
  Clock3,
  Globe,
  Import,
  Layers3,
  LayoutGrid,
  List,
  MessageCircle,
  Moon,
  PanelLeft,
  Search,
  Settings2,
  Sun,
  Wrench,
} from "lucide-react";
import { useText } from "./locale";
import type { SettingsSection, View } from "./navigation";
import "./command-palette.css";

export function CommandPalette({
  open,
  onOpenChange,
  theme,
  language,
  sidebarCollapsed,
  layout,
  onNavigate,
  onToggleTheme,
  onToggleLanguage,
  onToggleSidebar,
  onToggleLayout,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  theme: string;
  language: "zh" | "en";
  sidebarCollapsed: boolean;
  layout: "grid" | "list";
  onNavigate: (view: View, section?: SettingsSection) => void;
  onToggleTheme: () => void;
  onToggleLanguage: () => void;
  onToggleSidebar: () => void;
  onToggleLayout: () => void;
}) {
  const t = useText();
  const run = (fn: () => void) => {
    onOpenChange(false);
    fn();
  };

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fm-cmd-overlay" />
        <Dialog.Content
          className="fm-cmd-dialog"
          aria-label={t("快捷命令中心", "Command palette")}
        >
          <Dialog.Title className="sr-only">{t("快捷命令中心", "Command palette")}</Dialog.Title>
          <Dialog.Description className="sr-only">
            {t("快速切换视图、MCP 中心、主题与布局", "Quickly switch views, MCP hub, theme and layout")}
          </Dialog.Description>
          <Command className="fm-cmd-root" label={t("快捷命令", "Commands")}>
            <div className="fm-cmd-input-row">
              <Search size={17} aria-hidden="true" />
              <Command.Input
                autoFocus
                placeholder={t("输入命令、视图或设置名称… (Esc 关闭)", "Type a command, view, or setting… (Esc to close)")}
              />
              <kbd className="fm-cmd-kbd">ESC</kbd>
            </div>
            <Command.List className="fm-cmd-list">
              <Command.Empty className="fm-cmd-empty">
                {t("没有匹配的命令", "No matching commands")}
              </Command.Empty>

              <Command.Group heading={t("核心工作区", "Workspace")} className="fm-cmd-group">
                <Command.Item className="fm-cmd-item" onSelect={() => run(() => onNavigate("library"))}>
                  <BookmarkIcon size={16} />
                  <span>{t("全部书签与阅读", "All bookmarks & reader")}</span>
                </Command.Item>
                <Command.Item className="fm-cmd-item" onSelect={() => run(() => onNavigate("sessions"))}>
                  <Clock3 size={16} />
                  <span>{t("记忆时间线与浏览批次", "Memory timeline & saving sessions")}</span>
                </Command.Item>
                <Command.Item className="fm-cmd-item" onSelect={() => run(() => onNavigate("chat"))}>
                  <MessageCircle size={16} />
                  <span>{t("AI 知识库对话", "AI library chat")}</span>
                </Command.Item>
                <Command.Item className="fm-cmd-item" onSelect={() => run(() => onNavigate("settings", "mcp"))}>
                  <Layers3 size={16} />
                  <span>{t("MCP Agent 协作中心（13 个工具）", "MCP Agent Hub (13 tools)")}</span>
                </Command.Item>
                <Command.Item className="fm-cmd-item" onSelect={() => run(() => onNavigate("tasks"))}>
                  <Wrench size={16} />
                  <span>{t("后台任务与链接健康", "Background tasks & link health")}</span>
                </Command.Item>
                <Command.Item className="fm-cmd-item" onSelect={() => run(() => onNavigate("import"))}>
                  <Import size={16} />
                  <span>{t("导入书签 / 批量网址 / 站点扫描", "Import bookmarks / URLs / site crawl")}</span>
                </Command.Item>
              </Command.Group>

              <Command.Group heading={t("外观与布局", "Appearance & layout")} className="fm-cmd-group">
                <Command.Item className="fm-cmd-item" onSelect={() => run(onToggleSidebar)}>
                  <PanelLeft size={16} />
                  <span>{sidebarCollapsed ? t("展开左侧目录栏", "Expand directory sidebar") : t("收起左侧目录栏（宽屏阅读）", "Collapse directory sidebar (wide reading)")}</span>
                  <kbd className="fm-cmd-kbd">Ctrl+B</kbd>
                </Command.Item>
                <Command.Item className="fm-cmd-item" onSelect={() => run(onToggleTheme)}>
                  {theme === "dark" ? <Sun size={16} /> : <Moon size={16} />}
                  <span>{theme === "dark" ? t("切换为浅色光感瓷釉主题", "Switch to Porcelain Light theme") : t("切换为深色黑曜玻璃主题", "Switch to Obsidian Glass Dark theme")}</span>
                </Command.Item>
                <Command.Item className="fm-cmd-item" onSelect={() => run(onToggleLayout)}>
                  {layout === "grid" ? <List size={16} /> : <LayoutGrid size={16} />}
                  <span>{layout === "grid" ? t("切换为紧凑列表视图", "Switch to compact list view") : t("切换为瓷釉卡片网格视图", "Switch to porcelain card grid view")}</span>
                </Command.Item>
                <Command.Item className="fm-cmd-item" onSelect={() => run(onToggleLanguage)}>
                  <Globe size={16} />
                  <span>{language === "zh" ? "Switch interface to English" : "切换界面为简体中文"}</span>
                </Command.Item>
              </Command.Group>

              <Command.Group heading={t("设置直达", "Settings")} className="fm-cmd-group">
                <Command.Item className="fm-cmd-item" onSelect={() => run(() => onNavigate("settings", "models"))}>
                  <Settings2 size={16} />
                  <span>{t("AI 模型、Agent 与思考档位", "AI models, agents & reasoning")}</span>
                </Command.Item>
                <Command.Item className="fm-cmd-item" onSelect={() => run(() => onNavigate("settings", "sync"))}>
                  <Settings2 size={16} />
                  <span>{t("共享文件夹设备同步", "Shared-folder device sync")}</span>
                </Command.Item>
                <Command.Item className="fm-cmd-item" onSelect={() => run(() => onNavigate("settings", "extension"))}>
                  <Settings2 size={16} />
                  <span>{t("浏览器扩展配对与队列", "Browser extension pairing & queue")}</span>
                </Command.Item>
              </Command.Group>
            </Command.List>
          </Command>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
