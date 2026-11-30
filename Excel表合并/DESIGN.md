---
name: Excel字段合并
description: 会计工作台上的字段对齐合并工具
colors:
  ink: "#15231C"
  muted: "#4B5C54"
  paper: "#EEF3EF"
  surface: "#FFFFFF"
  rail: "#1B6B45"
  rail-deep: "#0F3F2A"
  chip: "#D7EDE3"
  line: "#C5D5CB"
  brass: "#B8892D"
  warn: "#B45309"
  danger: "#B42318"
typography:
  body:
    fontFamily: "Microsoft YaHei UI, Segoe UI, sans-serif"
    fontSize: "13px"
    fontWeight: 400
    lineHeight: 1.4
  title:
    fontFamily: "Microsoft YaHei UI, Segoe UI, sans-serif"
    fontSize: "18px"
    fontWeight: 600
    lineHeight: 1.25
rounded:
  sm: "6px"
  md: "10px"
spacing:
  sm: "8px"
  md: "12px"
  lg: "20px"
components:
  button-primary:
    backgroundColor: "{colors.rail}"
    textColor: "#FFFFFF"
    rounded: "{rounded.sm}"
    padding: "8px 16px"
    height: "34px"
---

# Design System: Excel字段合并

## Overview

**Creative North Star: "Ledger Rail"**

这是一张铺在会计桌上的字段轨道：左边是待合并的工作簿纸叠，中间是勾选后锁进轨道的字段，底部是即将写出的结果。灯光是办公室冷白荧光灯，所以底是冷绿灰纸色，不是奶茶色稿纸。

**Key Characteristics:**
- 深绿只出现在主按钮、表头和当前勾选。
- 铜金色只出现在 logo 纸夹，不铺到按钮。
- 密度按对表工作设计，一屏看完来源、字段和预览。

## Colors

办公室冷光下的账本绿，不是 Excel 品牌色复制。

### Primary
- **Rail Green** (`#1B6B45`): 开始合并、表头底、当前选中。

### Neutral
- **Ink** (`#15231C`): 正文。
- **Paper** (`#EEF3EF`): 窗口底。
- **Surface** (`#FFFFFF`): 卡片和工作区。
- **Line** (`#C5D5CB`): 分割线。

**The One Rail Rule.** 绿色只承担行动和选中。大面积背景保持纸色。

## Typography

**Body Font:** Microsoft YaHei UI / Segoe UI

中文桌面工具用系统黑体，不用展示衬线。标题 18px 半粗，正文 13px，表头 12px。

## Layout

左来源、右字段、下预览。默认约 1280×800，不低于 1020×680。间距 8/12/20。标题上方留白大于下方。

## Elevation & Depth

卡片用 1px 线，不用大阴影。主按钮可有很轻的下落影。

## Shapes

控件圆角 6px，卡片 10px。字段芯片是短胶囊，不是大 pill 广告按钮。

## Components

### Buttons
主按钮深绿白字；次按钮白底绿线。禁用态降低对比但仍可读。

### Field chips
选中字段显示为浅绿芯片，关键字段多一枚“键”标记。

## Do's and Don'ts

### Do:
- **Do** 把 logo 放在标题左侧，任务栏和 exe 用同一枚 ico。
- **Do** 用字段名说话：启用、关键字段、来源列。

### Don't:
- **Don't** 用霓虹暗色或奶茶衬线稿纸风。
- **Don't** 用 emoji 当图标。
