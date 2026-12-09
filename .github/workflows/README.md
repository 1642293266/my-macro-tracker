# 个人投委会 · 全自动水位自检与出手决策器（GitHub Pages 版）

这套包包含：
- `fetch_macro.py`：自动抓取 A 股成交额（东方财富公开接口）与美国 10Y / 10Y TIPS / 3M 国债收益率（美联储 FRED 官方 CSV），写入 `data.json`。
- `.github/workflows/update.yml`：GitHub Actions 定时任务（每个工作日及周日北京时间 16:00 自动更新，也可在网页端手动点一次运行）。
- `index.html`：打开即自动读取最新 `data.json` 并输出四大资金池操作指令（支持手机与电脑任何浏览器访问）。

## 3 分钟部署步骤
1. 登录 GitHub，新建一个公开仓库（例如 `my-macro-tracker`）。
2. 把本压缩包里的全部文件（注意保留 `.github/workflows/update.yml` 路径）上传到仓库根目录。
3. 打开仓库 **Settings → Actions → General**，在底部 *Workflow permissions* 勾选 **Read and write permissions** 并保存（让定时脚本有权限自动提交 `data.json`）。
4. 打开仓库 **Settings → Pages**，Source 选 **Deploy from a branch**，分支选 `main` / `/ (root)` 并保存。
5. 等 1 分钟，GitHub 会给你一个固定网址 `https://你的用户名.github.io/my-macro-tracker/`，收藏到手机桌面即可随时打开。
