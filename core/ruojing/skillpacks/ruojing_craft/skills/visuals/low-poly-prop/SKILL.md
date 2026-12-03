---
name: low-poly-prop
description: 制作可在目标镜头辨认的低模硬表面道具，用实际导出的 GLB 核对单位、材质、面数与碰撞代理。
---
# 低模道具制作与实测交付

先问关卡人员要目标视角、占地、角色要从哪边通过，以及同类道具的同屏数量。选一件代表物定轮廓和用色。系缆桩用宽脚、窄身、突出的桩帽三段就能读出用途。远景同组可以换高度和帽形，保留底座比例和表示可互动件的亮色。把三角面留给玩家在目标尺寸确实看得见的轮廓。

读 `assets/mooring-post.json` 可取得一组完整的 build_parametric_model 参数。核对项目要求后由建模师构建、检查返回的几何报告，import_asset 到约定路径。将 `assets/mooring-delivery.json` 的对应模型项并入工程现有 MODEL_DELIVERY.json。用 check_model_delivery 在导入后的 GLB 上核对尺寸、原点、材质和面数。模板数值仅适用于所附模型。

用 `references/mooring-check.md` 交接通行边界和运行复测。几何报告里注明实际数值、模型路径与工程版本。代理网格需要工程绑定，轮廓是否够清楚要看关卡机位，角色是否会被卡住要在游戏里走一遍。
