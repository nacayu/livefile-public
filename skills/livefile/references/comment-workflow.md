# 评论工作流（公开版）

## 读批注

```
curl -u <账号>:<密码> http://127.0.0.1:5191/api/comments/<document_id>
```

返回：`comments`（含 `id`、`parent_id`、`author`、`text`、`anchor`、`stale`）、`source_hash`、`deleted_count`。

- `anchor.exact` 是被选中的原文，`prefix`/`suffix` 是前后文，用来在源文件里唯一定位。
- `stale=true` 表示源文件在批注后变过，锚点可能对不上，先重新定位再改。
- `author` 是写批注的账号名，由服务端写入，客户端传什么都无效。

## 改文件

- 只改批注指出的问题；改完不用重新 publish，刷新页面就是新版。
- 生成物按生成链改源头：HTML 报告改源文件再 build，PPT 改 .pptx 再导出，不要直接改导出物。

## 回评论

```
curl -u <账号>:<密码> -X POST http://127.0.0.1:5191/api/comments/<document_id> \
  -H 'Content-Type: application/json' -H 'Origin: http://127.0.0.1:5191' \
  -d '{"parent_id": 12, "text": "已改：把第三段数字换成最新口径", "source_hash": "<GET 返回的 hash>"}'
```

- `source_hash` 和当前不一致会返回 409：先重新 GET，看新版再回。
- `text` ≤ 10000 字符；回复必须伴随真实改动，不能只回评论不改文件。
- 删除评论只有管理员能做（`DELETE /api/comments/<document_id>/<comment_id>`），普通账号返回 403。

## 附件

- 上传：`POST /api/comments/<document_id>/attachments`（multipart，字段 `file`），返回附件 id，评论里带 `attachment_ids` 引用。
- 下载：`GET /api/attachments/<attachment_id>`，同样需要登录。
