# Git 使用指南（新手版）

> 本指南面向 Git 零基础用户，跟着步骤一步步操作即可上手。

---

## 0. 第一次使用 Git 前的准备工作

### 0.1 安装 Git

- **Windows**: 下载 [Git for Windows](https://git-scm.com/download/win)，安装时一路 Next 即可
- **Mac**: 终端输入 `git --version`，如果没有安装会自动提示安装
- **Linux**: `sudo apt install git`（Ubuntu/Debian）或 `sudo yum install git`（CentOS）

安装完成后，打开终端（Windows 用户打开 **Git Bash**），输入以下命令验证：

```bash
git --version
```

能看到版本号就说明安装成功了。

### 0.2 配置你的身份信息

Git 需要知道你是谁，这样才能在提交记录中标识你。**只需要配置一次：**

```bash
git config --global user.name "你的名字"
git config --global user.email "你的邮箱@example.com"
```

> 例如：`git config --global user.name "张三"`

### 0.3 配置默认分支名（可选）

```bash
git config --global init.defaultBranch main
```

---

## 1. 下载仓库到本地

```bash
git clone <仓库地址>.git
```

> **仓库地址从哪里来？**
>
> 打开 GitHub/GitLab 仓库页面，点击绿色的 **Code** 按钮，复制 HTTPS 地址即可。

克隆完成后，进入项目目录：

```bash
cd <项目文件夹名>
```

---

## 2. 创建并切换到你的分支

**为什么要创建分支？** 分支就像你的"草稿纸"，在上面随便改都不会影响别人的代码。

```bash
# 推荐：一步创建+切换
git checkout -b <你的分支名>
```

**分支命名建议：**

| 场景 | 命名示例 |
|------|----------|
| 按功能命名 | `feature/add-chart` |
| 按修复命名 | `fix/data-bug` |
| 按个人命名 | `zhangsan/analysis` |

> 已创建过的分支，之后进入只需切换：
> ```bash
> git checkout <你的分支名>
> ```

---

## 3. 日常工作流程（最重要！）

每次开始工作前，建议先拉取最新的代码：

```bash
# 拉取远程最新代码到本地
git pull
```

然后按以下三步提交你的修改：

### Step 1：查看你改了什么

```bash
git status
```

这会列出所有你修改过的文件，红色表示还没暂存，绿色表示已经暂存。

### Step 2：选择要提交的文件

```bash
# 提交指定文件
git add <文件1路径> <文件2路径>

# 或者一次性添加所有修改
git add .
```

> **注意：** `git add .` 会添加所有改动，如果有不想提交的临时文件，请用指定文件的方式。

### Step 3：提交并推送

```bash
# 提交到本地仓库（-m 后面写本次修改的简要说明）
git commit -m "添加了数据分析功能"

# 推送到远程仓库
git push
```

### 全新分支第一次推送

如果这是一个新分支，远程仓库还没有，需要加 `-u` 参数：

```bash
git push -u origin <你的分支名>
```

以后再推送直接 `git push` 就行了。

---

## 4. 查看和对比修改

### 查看提交历史

```bash
# 查看简洁的提交记录
git log --oneline
```

### 查看具体改了什么

```bash
# 查看尚未暂存的修改内容
git diff

# 查看某个文件的修改内容
git diff <文件路径>
```

---

## 5. 撤销和回退（写错了不要慌）

### 撤销工作区的修改（还没 add）

```bash
# 撤销某个文件的修改（恢复到上次 commit 的状态）
git checkout -- <文件路径>

# 撤销所有文件的修改
git checkout -- .
```

> **注意：** 这个操作不可恢复，请确认你真的不要这些修改了。

### 取消暂存（add 了但还没 commit）

```bash
git reset HEAD <文件路径>
```

### 暂存当前工作（临时切换任务）

```bash
# 把当前修改暂存起来
git stash

# 之后恢复暂存的修改
git stash pop
```

---

## 6. 合并代码到主分支

当你的功能开发完成，需要合并到主分支时：

```bash
# 1. 先切换到主分支
git checkout main

# 2. 拉取最新的主分支代码
git pull

# 3. 合并你的分支
git merge <你的分支名>

# 4. 推送到远程
git push
```

---

## 7. 常见问题

### Q: push 被拒绝怎么办？

```bash
# 先拉取远程最新代码，再推送
git pull
git push
```

### Q: 合并冲突了怎么办？

冲突时 Git 会在文件中标记冲突内容：

```
<<<<<<< HEAD
你当前的代码
=======
别人的代码
>>>>>>> branch-name
```

手动选择保留哪部分（删掉不需要的代码和标记符号），然后：

```bash
git add <冲突文件>
git commit -m "解决合并冲突"
git push
```

### Q: 不小心提交了错误的代码怎么办？

```bash
# 撤销最近一次 commit（保留修改）
git reset --soft HEAD~1

# 撤销最近一次 commit（丢弃修改，慎用！）
git reset --hard HEAD~1
```

### Q: 想看当前在哪个分支？

```bash
git branch
```

当前分支前面会有 `*` 标记。

---

## 8. 常用命令速查表

| 命令 | 作用 |
|------|------|
| `git status` | 查看当前状态 |
| `git add .` | 添加所有修改 |
| `git commit -m "说明"` | 提交修改 |
| `git push` | 推送到远程 |
| `git pull` | 拉取远程最新代码 |
| `git branch` | 查看所有分支 |
| `git checkout <分支名>` | 切换分支 |
| `git log --oneline` | 查看提交历史 |
| `git diff` | 查看修改内容 |
| `git stash` | 暂存当前修改 |
| `git stash pop` | 恢复暂存的修改 |

---

## 9. 推荐的每日工作流

```
开始工作 → git pull          （拉取最新代码）
         → 编写/修改代码
         → git status         （看看改了什么）
         → git add .          （添加修改）
         → git commit -m "xx" （提交）
         → git push           （推送）
结束工作
```

> **小贴士：** 经常 `commit` 和 `push`，不要攒太多改动一次性提交，这样出问题时更容易回退。
