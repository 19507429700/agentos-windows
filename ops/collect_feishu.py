"""飞书消息采集：以你本人身份增量拉取群聊（和私聊）消息，存成 Markdown 原文。

以你自己的账号运行（授权凭证在 ~/.agentos/，agentos 读不到）：
  python3 ops/collect_feishu.py
先运行过 ops/feishu_auth.py。第一次拉最近 FEISHU_INITIAL_DAYS 天（默认 30）。

范围：你所在的全部群聊；私聊靠「搜索消息」接口找出会话，需要开通「获取消息搜索结果」权限并重新授权，
      没开通时跳过私聊，只采群聊。云文档也读下来：聊天、邮件里出现过链接的，加上「我的云盘」「我的文档库」里的全部；
      文档按块转 Markdown（表格保留、图片下载到同名「-图片」文件夹），电子表格、多维表格转成表格（见 feishu_docs.py）。
      聊天里出现的妙记存文字记录；另存未来 7 天日程。
输出：$AGENTOS_RAW/feishu/<日期>/<会话名>-<会话ID后6位>.md，每条一行「- 时:分 发送人：内容」，只追加。
状态：~/.agentos/feishu_state.json（每个会话采到哪条、已知私聊、发送人名字缓存）

底线：只读不发；原文只追加不修改；拉取失败退出码非 0（供告警）。只用标准库，兼容 /usr/bin/python3（3.9）。
"""

from __future__ import annotations

import json
import logging
import os
import re
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import feishu_docs as fd  # noqa: E402
import feishu_user as fu  # noqa: E402

log = logging.getLogger("collect_feishu")

SEARCH_PAGE = 30  # 搜索接口单页上限


# ---------- 状态 ----------

def state_path() -> Path:
    return fu.STATE_DIR / "feishu_state.json"


def load_state() -> dict:
    try:
        st = json.loads(state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        st = {}
    for k in ("chats", "p2p", "names"):
        st.setdefault(k, {})
    return st


def save_state(st: dict) -> None:
    path = state_path()
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False, indent=1)
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


# ---------- 消息内容 ----------

def message_text(item: dict, names: dict) -> str | None:
    """把一条消息转成一行可读文字；已删除的返回 None。"""
    if item.get("deleted"):
        return None
    mtype = item.get("msg_type", "")
    try:
        c = json.loads((item.get("body") or {}).get("content") or "{}")
    except ValueError:
        c = {}
    if mtype == "text":
        text = c.get("text", "")
        for m in item.get("mentions") or []:  # @_user_1 → @名字
            text = text.replace(m.get("key", "\0"), "@" + (m.get("name") or names.get(m.get("id"), "某人")))
        return text
    if mtype == "post":
        body = c if "content" in c else next(iter(c.values()), {}) if c else {}
        lines = [body.get("title", "")] if body.get("title") else []
        for para in body.get("content") or []:
            parts = []
            for el in para:
                tag = el.get("tag")
                if tag in ("text", "a"):
                    parts.append(el.get("text", ""))
                elif tag == "at":
                    parts.append("@" + (el.get("user_name") or "某人"))
                elif tag == "img":
                    parts.append("[图片]")
            lines.append("".join(parts))
        return "\n".join(lines)
    simple = {"image": "[图片]", "audio": "[语音]", "media": "[视频]", "sticker": "[表情]",
              "merge_forward": "[合并转发]", "share_chat": "[分享群名片]", "share_user": "[分享个人名片]",
              "system": "[系统消息]", "location": "[位置]", "video_chat": "[视频会议]"}
    if mtype == "file":
        return f"[文件] {c.get('file_name', '')}".strip()
    if mtype == "interactive":
        title = c.get("title") or ((c.get("header") or {}).get("title") or {}).get("content", "")
        return f"[卡片] {title}".strip()
    return simple.get(mtype, f"[{mtype}]")


def sender_name(item: dict, names: dict, http=fu.http_json) -> str:
    s = item.get("sender") or {}
    sid = s.get("id", "")
    if s.get("sender_type") != "user":
        if s.get("sender_type") == "app":
            return "agentos" if sid == os.environ.get("FEISHU_APP_ID") else "机器人"
        return s.get("sender_type") or "系统"
    if sid not in names:
        try:
            user = fu.api_get(f"/contact/v3/users/{sid}", {"user_id_type": "open_id"}, http).get("user") or {}
            names[sid] = user.get("name") or sid
        except fu.FeishuError:
            names[sid] = sid  # 外部联系人等查不到名字，就用 ID，下次不再重查
    return names[sid]


def safe_name(name: str) -> str:
    return re.sub(r"[\\/:*?\"<>|\s]+", "_", name).strip("_")[:40] or "未命名"


# ---------- 采集 ----------

def collect_chat(chat_id: str, title: str, kind: str, st: dict, raw_dir: Path,
                 initial_days: int, http=fu.http_json, now: float | None = None, my_id: str = "") -> int:
    """拉一个会话的新消息，按日期追加到原文文件，返回新存条数。st 就地更新。
    私聊没有群名：title 传空时，用这批消息里不是你（my_id）的那位发送人命名。"""
    now = time.time() if now is None else now
    cs = st["chats"].setdefault(chat_id, {})
    last_ms, last_ids = cs.get("last_ms", 0), set(cs.get("last_ids", []))
    start = last_ms // 1000 if last_ms else int(now - initial_days * 86400)
    by_day: dict[str, list[str]] = {}
    newest_ms, newest_ids, n = last_ms, set(last_ids), 0
    other = ""
    for item in fu.paginate("/im/v1/messages", {"container_id_type": "chat", "container_id": chat_id,
                                                "start_time": str(start), "sort_type": "ByCreateTimeAsc",
                                                "page_size": 50}, http):
        ms, mid = int(item.get("create_time", 0)), item.get("message_id", "")
        if ms < last_ms or (ms == last_ms and mid in last_ids):
            continue  # 上次已经存过
        if ms > newest_ms:
            newest_ms, newest_ids = ms, set()
        newest_ids.add(mid)
        text = message_text(item, st["names"])
        if text is None:
            continue
        dt = datetime.fromtimestamp(ms / 1000)
        first, *rest = (text or "（空）").split("\n")
        who = sender_name(item, st["names"], http)
        if not other and (item.get("sender") or {}).get("id") not in ("", my_id):
            other = who
        line = f"- {dt:%H:%M} {who}：{first}"
        by_day.setdefault(dt.strftime("%Y-%m-%d"), []).append("\n".join([line] + ["  " + r for r in rest]))
        n += 1
    if not title:
        title = f"私聊-{other}" if other else "私聊"
        if other:
            st["p2p"][chat_id] = title
    for day, lines in by_day.items():
        path = raw_dir / "feishu" / day / f"{safe_name(title)}-{chat_id[-6:]}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        new_file = not path.exists()
        with open(path, "a", encoding="utf-8") as f:  # 原文只追加
            if new_file:
                f.write(f"# {title}（{day}）\n\n- 会话: {chat_id}（{kind}）\n\n")
            f.write("\n".join(lines) + "\n")
    cs.update(last_ms=newest_ms, last_ids=sorted(newest_ids), title=title)
    return n


def discover_p2p(st: dict, initial_days: int, http=fu.http_json, now: float | None = None) -> None:
    """用「搜索消息」找出新出现的私聊会话 ID，记进 st["p2p"]。"""
    now = time.time() if now is None else now
    since = st.get("p2p_search_since") or (datetime.fromtimestamp(now) - timedelta(days=initial_days)) \
        .astimezone().isoformat(timespec="seconds")
    params = {"page_size": SEARCH_PAGE}
    while True:
        data = fu.api_post("/im/v1/messages/search", params,
                           {"query": "", "filter": {"chat_type": "p2p", "time_range": {"start_time": since}}}, http)
        for item in data.get("items") or []:
            meta = item.get("meta_data") or {}
            if meta.get("chat_id"):
                st["p2p"].setdefault(meta["chat_id"], "")
                if meta["chat_id"] not in st.setdefault("active_p2p",[]):st["active_p2p"].append(meta["chat_id"])
        if not data.get("has_more") or not data.get("page_token"):
            break
        params["page_token"] = data["page_token"]
    st["p2p_search_since"] = datetime.fromtimestamp(now).astimezone().isoformat(timespec="seconds")


class CollectionPaused(Exception):
    """Stop the whole collector, including nested readers that catch FeishuError."""


# The OS still wakes every 10 minutes. Only this collector is throttled.
HOUR = 3600
EVENT_INTERVAL = 2 * HOUR
ACTIVE_INTERVAL = 4 * HOUR
IDLE_INTERVAL = 12 * HOUR
COLD_CHAT_INTERVAL = 12 * HOUR
CALENDAR_INTERVAL = 12 * HOUR
LOCAL_MONTHLY_LIMIT = 9_000  # conservative request attempts, not the enterprise's bill


def quota_month():
    from datetime import timezone
    return datetime.now(timezone(timedelta(hours=8))).strftime("%Y-%m")


def usage_path():
    return fu.STATE_DIR / "feishu_collect_usage.json"


def load_usage():
    try:
        usage = json.loads(usage_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        usage = {}
    month = quota_month()
    if usage.get("month") != month:
        # Only the bill and the quota breaker expire. Keep cooldowns, unfinished
        # work, seen events and the requirement to obtain a personal grant.
        exhausted = usage.pop("blocked", False) or usage.get("calls", 0) >= LOCAL_MONTHLY_LIMIT
        old_month = usage.get("month", "")
        if isinstance(old_month, str) and re.fullmatch(r"\d{4}-\d{2}", old_month):
            history = usage.setdefault("history", {})
            history[old_month] = {k: usage[k] for k in ("calls", "by_kind", "by_route") if k in usage}
            usage["history"] = {k: history[k] for k in sorted(history)[-3:]}
        usage.update(month=month, calls=0, by_kind={}, by_route={})
        usage.pop("resume_after", None)
        if exhausted:
            from datetime import timezone
            from secrets import randbelow
            first = datetime.strptime(month, "%Y-%m").replace(tzinfo=timezone(timedelta(hours=8)))
            # Spread resumption over the first two hours, without delaying
            # machines which come back online later in the month.
            usage["resume_after"] = first.timestamp() + randbelow(EVENT_INTERVAL)
    return usage


def save_usage(usage):
    path = usage_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".usage-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(usage, out)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def _route_name(args, kwargs):
    # Only fixed labels are persisted. Never store URLs, tokens or object names.
    from urllib.parse import urlsplit
    url = kwargs.get("url") or next((a for a in args[:2] if isinstance(a, str)
                                     and a.startswith(("https://", "/"))), "")
    path = urlsplit(url).path.split("/open-apis/")[-1].lstrip("/")
    for prefix, label in (("drive/v1/metas/batch_query", "metadata"),
                          ("im/v1/messages/search", "message_search"),
                          ("im/v1/messages", "messages"), ("im/v1/chats", "chats"),
                          ("wiki/", "wiki"), ("docx/", "docx"), ("drive/", "drive"),
                          ("bitable/", "bitable"), ("sheets/", "sheets"),
                          ("minutes/", "minutes"), ("calendar/", "calendar"),
                          ("auth", "auth"), ("contact/", "contacts")):
        if path.startswith(prefix):
            return label
    return "other"


class Meter:
    def __init__(self, usage, checkpoint=None):
        self.usage = usage
        self.checkpoint = checkpoint
        self.kind = "chats"

    def request(self, fn, *args, **kwargs):
        if "month" in self.usage and self.usage["month"] != quota_month():
            raise BudgetWait()  # a previous month's lease cannot fund a new month
        if getattr(self, "left", 1) <= 0:
            raise BudgetWait()
        if hasattr(self, "left"):
            self.left -= 1
        routes = self.usage.setdefault("by_route", {})
        label = _route_name(args, kwargs)
        routes[label] = routes.get(label, 0) + 1
        counts = self.usage.setdefault("by_kind", {})
        counts[self.kind] = counts.get(self.kind, 0) + 1
        self.usage["calls"] = self.usage.get("calls", 0) + 1
        # Charge before I/O. An OS timeout must not make the next run forget requests.
        if self.checkpoint:
            self.checkpoint(self.usage)
        try:
            result = fn(*args, **kwargs)
        except fu.FeishuError as exc:
            if str(exc).split(" ", 1)[0] != "99991403":
                raise
            raise CollectionPaused() from None
        if isinstance(result, dict) and str(result.get("code")) == "99991403":
            raise CollectionPaused()
        return result

    def http(self, *args, **kwargs):
        return self.request(fu.http_json, *args, **kwargs)

    def image(self, *args, **kwargs):
        return self.request(fu.http_bytes, *args, **kwargs)

    def text(self, *args, **kwargs):
        return self.request(fu.http_text, *args, **kwargs)



class BudgetWait(Exception):
    """Checkpoint and yield. Never acknowledge an unfinished page."""


def portal_budget(usage, poll):
    from urllib.request import Request, HTTPRedirectHandler, ProxyHandler, build_opener
    class NoRedirect(HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None

    profile = {}
    if fu.STATE_DIR.resolve() != (Path.home()/".agentos").resolve():
        return {}
    local = fu.STATE_DIR / "cloud-upload-20261203/private/cloud-sync-profile.json"
    if local.exists():
        profile = json.loads(local.read_text("utf-8-sig"))
    elif sys.platform=="win32":
        binding=Path(os.environ["LOCALAPPDATA"])/"AgentOS-TeamSync/binding.dat"
        if not binding.exists():return {}
        from team_portal.member_sync import protect
        profile=json.loads(protect(binding.read_bytes(),True))
        profile["url"]="https://team.bitflows.cn"
    elif sys.platform=="darwin":
        config=fu.STATE_DIR/"team-cloud/device.json"
        if not config.exists():return {}
        from team_portal.mac import keychain
        profile=json.loads(config.read_text("utf8"))
        profile.update(token=keychain(profile["device"]),url="https://team.bitflows.cn")
    if not profile:return {}
    url=profile["url"].rstrip("/")
    loop=bool(re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}",url))
    if not loop and url!="https://team.bitflows.cn":raise BudgetWait()
    headers={"Authorization":"Bearer "+profile["token"],"Content-Type":"application/json"}
    if loop and profile.get("upstream_host"):
        if not re.fullmatch(r"127\.0\.0\.1:[0-9]{1,5}",profile["upstream_host"]):raise BudgetWait()
        headers["Host"]=profile["upstream_host"]
    app_id=fu.app_credentials()[0]
    remaining = LOCAL_MONTHLY_LIMIT - usage.get("calls", 0)
    payload = dict(app_id=app_id, poll=poll, want=min(remaining, 96 if usage.get("yielded") else 48))
    req=Request(url+"/api/sync/feishu-budget",json.dumps(payload).encode(),headers)
    with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=8) as response:
        data=json.loads(response.read(8192))
    if data.get("bound") is False:
        return {}
    if data.get("bound") is not True or data.get("month") != usage["month"]:
        raise BudgetWait()
    return data


def schedule(usage, now, retry):
    remaining = LOCAL_MONTHLY_LIMIT - usage.get("calls", 0)
    if remaining <= 0:
        raise BudgetWait()  # never reserve enterprise budget for an exhausted device

    if not retry and now < usage.get("resume_after", 0):
        return None
    previous = usage.get("last_attempt", usage.get("last_ok"))
    pending = usage.get("incomplete") or usage.get("yielded")
    gap = ACTIVE_INTERVAL if pending else EVENT_INTERVAL
    if not retry and previous is not None and 0 <= now - previous < gap:
        return None  # no event poll, reservation or Feishu request

    interval = min(IDLE_INTERVAL, ACTIVE_INTERVAL * 2 ** min(2, usage.get("idle_rounds", 0)))
    last_ok = usage.get("last_ok")
    idle = not retry and not pending and last_ok is not None and 0 <= now - last_ok < interval

    if idle:
        # An empty event probe does not change last_ok. Remember it separately
        # so the 10-minute task cannot poll the portal again immediately.
        probe = usage.get("last_probe")
        if probe is not None and 0 <= now - probe < EVENT_INTERVAL:
            return None
        usage["last_probe"] = now

    def changes(grant):
        return {k: v for k, v in grant.get("events", {}).items()
                if v > usage.get("seen", {}).get(k, 0)}

    try:
        grant = portal_budget(usage, idle)
        if not grant and usage.get("coordinated"):
            raise BudgetWait()
        if grant:
            usage["coordinated"] = True
        if grant.get("blocked"):
            raise CollectionPaused()
        if idle:
            if not changes(grant):
                return None
            grant = portal_budget(usage, False)
            if not grant:
                raise BudgetWait()
            if grant.get("blocked"):
                raise CollectionPaused()
        allowed = grant.get("allow") if grant else 96  # unbound local collector
        if type(allowed) is not int or allowed <= 0:
            raise BudgetWait()
        allowance = min(allowed, 96, remaining)
        return allowance, changes(grant)
    except (BudgetWait, CollectionPaused):
        raise
    except Exception as exc:
        from urllib.error import HTTPError
        if isinstance(exc, HTTPError) and exc.code == 403:
            log.warning("AgentOS HTTP 403  设备申请飞书采集预算被网站拒绝，本轮未请求飞书。请管理员检查网站设备权限，不要重复绑定。")
        else:
            log.warning("暂时无法向 AgentOS 申请采集预算，本轮不访问飞书。")
        raise BudgetWait() from None


def main(argv=None):
    lock=fu.STATE_DIR/"feishu-collector.lock"
    lock.parent.mkdir(parents=True,exist_ok=True)
    with lock.open("a+b") as f:
        try:
            if os.name=="nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
            else:
                import fcntl
                fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except OSError:
            log.warning("已有采集进程在运行，未重复执行。")
            return 1
        return locked_main(argv)


def locked_main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = sys.argv[1:] if argv is None else argv
    usage = load_usage()
    if usage.get("blocked") and args != ["--retry-quota"]:
        log.warning("99991403 飞书本月额度已耗尽，已暂停后台采集，本轮请求 0 次。下月自动恢复。")
        return 1  # keep the existing failure latch; do not announce a false recovery
    before = usage.get("calls", 0)
    if before >= LOCAL_MONTHLY_LIMIT:
        log.warning("本机本月飞书后台采集已达保护上限，下月恢复。")
        return 1  # do not move the last real attempt on every scheduler wake
    meter = None
    now = time.time()
    try:
        grant = schedule(usage, now, args == ["--retry-quota"])
        if not grant:
            if usage.get("incomplete") or usage.get("yielded"):
                log.warning("上轮采集未完成，正在等待补查。本轮飞书请求 0 次。")
                return 1  # do not announce a successful recovery on a skipped round
            log.info("暂无新事件或尚未到补查时间。本轮飞书请求 0 次。")
            return 0

        usage.update(last_attempt=now, incomplete=True)
        save_usage(usage)
        meter = Meter(usage, checkpoint=save_usage)
        meter.left, dirty = grant
        meter.events = dirty
        meter.active = False
        result = collect_round(load_state(), meter)
        if result == 0:
            # A resumed batch must only acknowledge events it started with.
            dirty = meter.events
            usage.update(last_ok=now, idle_rounds=0 if dirty or meter.active else
                         min(2, usage.get("idle_rounds", 0) + 1), yielded=False, incomplete=False)
            usage.setdefault("seen", {}).update(dirty)
            usage.pop("blocked", None)
        return result
    except BudgetWait:
        usage.update(last_attempt=now, incomplete=True)
        if meter is not None:
            usage["yielded"] = True
        if usage.get("calls", 0) >= LOCAL_MONTHLY_LIMIT:
            log.warning("本机本月飞书后台采集已达保护上限，下月恢复。")
        else:
            log.warning("预算不足或预算服务暂不可用，保留进度，至少四小时后再试。")
        return 1
    except CollectionPaused:
        usage["blocked"] = True
        log.error("99991403 飞书月额度耗尽。后台采集已暂停，下月自动恢复。已归档资料保留。")
        return 1
    finally:
        save_usage(usage)
        log.info("飞书采集请求 %d 次，本机本月已记录 %d 次（非企业额度）",
                 usage.get("calls", 0) - before, usage.get("calls", 0))


def collect_round(st, meter):
    http = meter.http
    raw_dir = Path(os.environ.get("AGENTOS_RAW", "") or Path(__file__).resolve().parent.parent / "spaces" / "me" / "raw")
    initial_days = int(os.environ.get("FEISHU_INITIAL_DAYS", "30"))
    # Persist a finite work list when the grant ends between conversations.
    # Otherwise a large account can spend every grant on the same chats and
    # never reach documents, transcripts or the calendar.
    batch = st.get("collector_batch")
    if batch is None:
        try:
            me = fu.api_get("/authen/v1/user_info", None, http)
            groups = list(fu.paginate("/im/v1/chats", {"page_size": 100}, http))
        except fu.FeishuError:
            log.error("飞书接口不可用，请检查网络或授权")
            return 1
        try:
            discover_p2p(st, initial_days, http)
        except fu.FeishuError:
            log.info("私聊发现失败，请检查权限或网络")
        targets = [(g["chat_id"], g.get("name") or "未命名群", "群聊") for g in groups]
        targets += [(cid, name, "私聊") for cid, name in st["p2p"].items()]
        targets.sort(key=lambda item: st["chats"].get(item[0], {}).get("polled", 0))
        batch = st["collector_batch"] = {
            "targets": targets, "next_chat": 0, "next_step": 0,
            "my_id": me.get("open_id", ""), "events": getattr(meter, "events", {}),
        }
    else:
        meter.events = batch["events"]
        meter.active = batch.get("active", False)
    targets = batch["targets"]
    for index in range(batch["next_chat"], len(targets)):
        chat_id, title, kind = targets[index]
        prior = st["chats"].get(chat_id, {})
        # A bot event is not evidence that every dormant group has changed.
        delay = COLD_CHAT_INTERVAL if prior.get("idle", 0) >= 3 else 0
        if chat_id in st.get("active_p2p", []):
            delay = 0
        if 0 <= time.time() - prior.get("polled", 0) < delay:
            batch["next_chat"] = index + 1
            continue
        try:
            n = collect_chat(chat_id, title, kind, st, raw_dir, initial_days, http=http, my_id=batch["my_id"])
            if n:
                meter.active = batch["active"] = True
            row = st["chats"][chat_id]
            row.update(polled=time.time(), idle=0 if n else min(3, row.get("idle", 0) + 1))
            log.info("%s：新存 %d 条", kind, n)
        except fu.FeishuError:
            batch["failed"] = True
            log.error("%s采集失败，详见本机接口状态", kind)
        except (BudgetWait, CollectionPaused):
            save_state(st)  # this conversation stays at the front of the queue
            raise
        batch["next_chat"] = index + 1
        save_state(st)
    batch.update(targets=[], next_chat=0)
    steps = (
        ("文档", lambda: collect_docs(st, raw_dir, http=http, fetch=meter.image,
                                      changed="docs" in batch["events"])),
        ("妙记", lambda: collect_minutes(st, raw_dir, http=http, fetch=meter.text)),
        ("日程", lambda: collect_calendar(raw_dir, http=http)),
    )
    for index in range(batch["next_step"], len(steps)):
        name, step = steps[index]
        try:
            meter.kind = {"文档": "docs", "妙记": "minutes", "日程": "calendar"}[name]
            if name == "日程" and st.get("calendar_checked") and 0 <= time.time() - st.get("calendar_checked", 0) < CALENDAR_INTERVAL:
                continue
            n = step()
            if name == "日程":
                st["calendar_checked"] = time.time()
            log.info("%s：%s", name, n)
        except fu.FeishuError:
            batch["failed"] = True
            log.error("%s采集失败，请检查权限或网络", name)
        except (BudgetWait, CollectionPaused):
            save_state(st)
            raise
        batch["next_step"] = index + 1
        save_state(st)
    failed = batch.get("failed")
    st.pop("collector_batch")
    if not failed:
        st.pop("active_p2p", None)
    save_state(st)
    return 1 if failed else 0


# ---------- 云文档：聊天和邮件里出现过链接的，加上我的云盘、我的文档库里的全部 ----------

DOC_LINK_RE = re.compile(r"https?://[\w.-]*(?:feishu\.cn|larksuite\.com)/(wiki|docx|sheets|base)/([A-Za-z0-9]{20,})")
LINK_KIND = {"wiki": "wiki", "docx": "docx", "sheets": "sheet", "base": "bitable"}
DOC_RECHECK_SEC = 4 * HOUR  # 批量比较元数据，有文档事件时也保留两小时缓存
DOC_FAIL_RETRY_SEC = 86400   # 读不了的（没权限、类型不支持）一天后再试


def why_unreadable(err: str) -> str:
    """把飞书错误码翻成一句人话（日志里看得懂为什么读不了）。"""
    for codes, text in ((("99991403",), "飞书企业本月 API 额度已用尽"),
                        (("99991679",), "飞书用户授权缺少所需权限，请核对个人授权范围"),
                        (("99991672",), "飞书应用缺少所需权限，请负责人核对应用权限和发布状态"),
                        (("1770032", "1770040", "131006", "permission denied", "403", "forbidden"), "无权读取，请核对应用权限、个人授权及文档可见范围"),
                        (("1770002", "1770003", "90215", "404", "not found", "131005"), "文档已删除或链接失效"),
                        (("91402", "1310214", "1069902"), "没有权限：文档是别人的、没分享给你")):
        if any(c in err.lower() for c in codes):
            return text
    return "读取失败"
DOC_LIST_EVERY_SEC = 6 * HOUR  # 聊天中的新链接仍可直接发现
DOC_TIME_BUDGET_SEC = 240    # 每轮最多花 4 分钟读文档，剩下的下一轮接着读（整个采集任务 8 分钟超时）
DOC_FMT = 2                  # 存法的版本：2 = 按块读、表格保留、图片下载。旧版存的会按新存法重读一次
SAVED_PREFIXES = ("文档-", "妙记-", "表格-", "多维表格-")
KIND_PREFIX = {"docx": "文档", "sheet": "表格", "bitable": "多维表格"}
KIND_NAME = {"docx": "文档", "sheet": "电子表格", "bitable": "多维表格"}


def scan_links(raw_dir: Path, pattern: re.Pattern):
    """扫 raw/feishu、raw/mail 里的链接（跳过已存下的文档、表格、妙记本身），逐个产出 (匹配, 所在文件)。"""
    for sub in ("feishu", "mail"):
        base = raw_dir / sub
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.md")):
            if p.name.startswith(SAVED_PREFIXES):
                continue
            try:
                text = p.read_text("utf-8", errors="replace")
            except OSError:
                continue
            for m in pattern.findall(text):
                yield m, p


def find_doc_links(raw_dir: Path) -> dict[str, str]:
    """返回聊天、邮件里出现过的云文档链接 {token: wiki|docx|sheet|bitable}。"""
    links: dict[str, str] = {}
    for (kind, token), _ in scan_links(raw_dir, DOC_LINK_RE):
        links.setdefault(token, LINK_KIND[kind])
    return links


def refresh_my_docs(st: dict, http=fu.http_json, now: float | None = None) -> str:
    """按缓存间隔列出「我的云盘」「我的文档库」，结果存在 st["my_docs"]。返回出错说明（没有就是空串）。"""
    now = time.time() if now is None else now
    if now - st.get("my_docs_at", 0) < DOC_LIST_EVERY_SEC:
        return ""
    old = st.get("my_docs") or {}
    new, errs = {}, []
    for where, lister in (("云盘", fd.list_drive), ("文档库", fd.list_my_library)):
        try:
            for it in lister(http):
                new[it["token"]] = {k: it.get(k, "") for k in ("kind", "title", "obj_type", "obj_token", "where")}
        except fu.FeishuError as e:
            errs.append(f"{where}：请检查权限或网络")
            new.update({t: v for t, v in old.items() if v.get("where") == where})  # 这次没列成，沿用上次的
    st["my_docs"], st["my_docs_at"] = new, now
    return "；".join(errs)


class ImageSaver:
    """把文档里的图片下载到 <文件名>-图片/ 下，返回放在原位置的 ![图N](路径)。路径从项目文件夹根目录算起。"""

    def __init__(self, img_dir: Path, raw_dir: Path, http, fetch):
        self.img_dir, self.http, self.fetch = img_dir, http, fetch
        self.rel = "spaces/me/raw/" + img_dir.relative_to(raw_dir).as_posix()
        self.n = self.saved = self.failed = 0

    def __call__(self, token_or_url: str, label: str = "图") -> str:
        self.n += 1
        i = self.n
        if i > fd.MAX_IMAGES:
            return f"[{label}{i}：图片太多，没有下载]"
        try:
            data, ctype = fd.media_download(token_or_url, self.http, self.fetch)
        except fu.FeishuError as e:
            self.failed += 1
            return f"[{label}{i}：没下载下来（{str(e)[:80]}）]"
        if len(data) > fd.MAX_IMAGE_BYTES:
            return f"[{label}{i}：图片超过 20MB，没有保存]"
        self.img_dir.mkdir(parents=True, exist_ok=True)
        name = f"{i:02d}{fd.sniff_image_ext(data, ctype) or '.bin'}"
        (self.img_dir / name).write_bytes(data)
        self.saved += 1
        return f"![{label}{i}]({self.rel}/{name})"

    def attachment(self, a: dict) -> str:
        """多维表格的附件：图片下载，其他文件只记名字。"""
        name = a.get("name") or ""
        if (a.get("type") or "").lower().startswith("image/") or name.lower().endswith(fd.IMAGE_EXTS):
            return self(a.get("url") or a.get("file_token", ""))
        return f"[附件] {name}".strip()


def _granted_scope() -> str:
    """当前授权里开了哪些权限（重新授权后会变）。"""
    try:
        return " ".join(sorted(json.loads(fu.token_file().read_text(encoding="utf-8")).get("scope", "").split()))
    except (OSError, ValueError):
        return ""


def _meta_query(body, http, st, now):
    # Both batched checks and sheet fallback use this permission. One denial
    # buys a day of silence, or until the authorized scope actually changes.
    scopes = set((st or {}).get("docs_scope", "").split())
    if "drive:drive:readonly" in scopes and not scopes.intersection(
            ("drive:drive.metadata:readonly", "drive:drive")):
        # Ordinary drive listing and metadata are separate grants. An old token
        # cannot be upgraded by retrying. Keep the bounded per-file fallback.
        return None
    if st is not None and 0 < st.get("metadata_retry_after", 0) - now <= 86400:
        return None
    try:
        return fu.api_post("/drive/v1/metas/batch_query", None, body, http).get("metas") or []
    except fu.FeishuError as exc:
        code = str(exc).split(" ", 1)[0]
        if code in ("99991679", "99991672") and st is not None:
            st["metadata_retry_after"] = now + 86400
            log.warning("飞书 %s 文档元信息缺少%s权限，暂停批量查询一天，保留其他已授权采集。",
                        code, "用户授权" if code == "99991679" else "应用")
        return None


def _modified_time(token: str, doc_type: str, http, st=None, now=None) -> str | None:
    """电子表格没有版本号，用「最后修改时间」判断改没改过；查不到返回 None。"""
    metas = _meta_query({"request_docs": [{"doc_token": token, "doc_type": doc_type}]},
                        http, st, time.time() if now is None else now)
    return str(metas[0].get("latest_modify_time")) if metas and metas[0].get("latest_modify_time") else None


def _out_stem(raw_dir: Path, day: str, prefix: str, title: str, token: str, now: float) -> str:
    """文件名主干；同一天又存一版就加时间，原文不覆盖。"""
    base = f"{prefix}-{safe_name(title)}-{token[-6:]}"
    folder = raw_dir / "feishu" / day
    for stem in (base, f"{base}-{datetime.fromtimestamp(now):%H%M}", f"{base}-{datetime.fromtimestamp(now):%H%M%S}"):
        if not (folder / f"{stem}.md").exists():
            return stem
    return f"{base}-{int(now * 1000)}"


def _same_sheet_snapshot(raw_dir, saved, token, title, body):
    """Compare the last actual sheet, ignoring date-only revision metadata."""
    if not saved:
        return False
    try:
        path = (raw_dir / saved).resolve()
        if not path.is_relative_to((raw_dir / "feishu").resolve()) or path.suffix != ".md":
            return False
        previous = path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError, ValueError):
        return False
    header, sep, text = previous.partition("\n\n---\n\n")
    return bool(sep and header.startswith(f"# {title}\n\n- 飞书电子表格：{token}（版本 ")
                and text == body.replace("\r\n", "\n") + "\n")


def _read_one(kind: str, obj_token: str, token: str, title: str, d: dict, st: dict, raw_dir: Path,
              now: float, http, fetch) -> int | None:
    """读一份云文档并存下来，返回下载的图片数；没改过返回 None。读不了抛 FeishuError。"""
    if kind == "docx":
        doc = fu.api_get(f"/docx/v1/documents/{obj_token}", None, http).get("document") or {}
        rev, title = doc.get("revision_id"), doc.get("title") or title or "未命名文档"
    elif kind == "bitable":
        app = fu.api_get(f"/bitable/v1/apps/{obj_token}", None, http).get("app") or {}
        rev, title = app.get("revision"), app.get("name") or title or "未命名多维表格"
    else:  # sheet
        rev = _modified_time(obj_token, "sheet", http, st, now) or datetime.fromtimestamp(now).strftime("日-%Y-%m-%d")
    d.pop("error", None)
    if title:
        d["title"] = title
    saved = d.get("saved")
    if (rev is not None and str(rev) == str(d.get("rev")) and d.get("fmt") == DOC_FMT
            and (kind != "sheet" or (saved and (raw_dir / saved).is_file()))):
        return None  # 没改过
    day = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
    if kind == "sheet":
        title, body = fd.read_sheet(obj_token, http)
        d["title"] = title
        if _same_sheet_snapshot(raw_dir, saved, token, title, body):
            d.update(rev=rev, fmt=DOC_FMT)
            return None
    stem = _out_stem(raw_dir, day, KIND_PREFIX[kind], title or "未命名", token, now)
    saver = ImageSaver(raw_dir / "feishu" / day / f"{stem}-图片", raw_dir, http, fetch)
    if kind == "docx":
        body, embedded = fd.read_docx(obj_token, saver, http)
        for ekind, etok in embedded:  # 文档里内嵌的表格，下一轮单独读
            if etok:
                st.setdefault("doc_embedded", {})[etok] = ekind
    elif kind == "bitable":
        _, _, body = fd.read_bitable(obj_token, saver.attachment, http)
    path = raw_dir / "feishu" / day / f"{stem}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    pics = f"；图片 {saver.saved} 张，在同名「-图片」文件夹里" if saver.saved else ""
    if obj_token != token:
        pics += "；知识库"
    path.write_text(f"# {title}\n\n- 飞书{KIND_NAME[kind]}：{token}（版本 {rev}，"
                    f"{datetime.fromtimestamp(now):%Y-%m-%d %H:%M} 读取{pics}）\n\n---\n\n{body}\n", "utf-8")
    d.update(rev=rev, fmt=DOC_FMT, saved=path.relative_to(raw_dir).as_posix(), img_failed=saver.failed)
    return saver.saved


def _metadata(due, docs, http, st=None, now=None):
    """Use token/type pairs, never response order. Missing data falls back to a revision check."""
    refs = {}
    for token, it in due:
        d = docs.get(token, {})
        kind = it.get("kind")
        obj = token
        if kind == "wiki":
            kind = it.get("obj_type") or d.get("resolved_kind")
            obj = it.get("obj_token") or d.get("resolved_token")
        if obj and kind in KIND_PREFIX:
            refs.setdefault((obj, kind), []).append(token)
    result = {}
    pairs = list(refs)
    if len(pairs) < 5:
        return result
    for offset in range(0, len(pairs), 50):
        chunk = pairs[offset:offset + 50]
        body = {"request_docs": [{"doc_token": t, "doc_type": k} for t, k in chunk]}
        rows = _meta_query(body, http, st, time.time() if now is None else now)
        if rows is None:
            break  # no new permission is required for the original per-file path
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = (row.get("doc_token"), row.get("doc_type"))
            stamp = str(row.get("latest_modify_time") or "")
            if key not in chunk or not stamp.isdigit() or int(stamp) <= 0:
                continue
            for token in refs[key]:
                result[token] = [*key, stamp, row.get("title") or ""]
    return result


def _due_documents(targets, docs, now, changed=False):
    recheck = EVENT_INTERVAL if changed else DOC_RECHECK_SEC
    for token, it in targets.items():
        d = docs.get(token, {})
        if d.get("fmt") == DOC_FMT:
            wait = DOC_FAIL_RETRY_SEC if d.get("error") else recheck
            if (d.get("checked") and 0 <= now - d["checked"] < wait
                    and not str(d.get("error", "")).startswith("99991403")):
                continue
        yield token, it


def collect_docs(st: dict, raw_dir: Path, http=fu.http_json, now: float | None = None, fetch=None,
                 budget_sec: float = DOC_TIME_BUDGET_SEC, changed: bool = False) -> str:
    """把云文档存成 raw/feishu/<日期>/文档-|表格-|多维表格-<标题>-<ID后6位>.md，图片存在同名「-图片」文件夹。
    来源：聊天和邮件里出现过的链接 + 我的云盘 + 我的文档库 + 文档里内嵌的表格。改过就另存一份新版本。"""
    now = time.time() if now is None else now
    started = time.monotonic()
    docs = st.setdefault("docs", {})
    scope = _granted_scope()
    if scope != st.get("docs_scope"):  # 重新授权、权限变了：读不了的、图片没下载下来的马上重读，云盘和文档库马上重列
        for d in docs.values():
            if d.get("error"):
                d["checked"] = 0
            if d.get("img_failed"):
                d["checked"], d["rev"] = 0, None
        st.pop("metadata_retry_after", None)
        st["my_docs_at"], st["docs_scope"] = 0, scope
    list_err = refresh_my_docs(st, http, now)
    targets: dict[str, dict] = {tok: {"kind": k} for tok, k in find_doc_links(raw_dir).items()}
    for tok, it in (st.get("my_docs") or {}).items():
        targets.setdefault(tok, it)
    for tok, k in (st.get("doc_embedded") or {}).items():
        targets.setdefault(tok, {"kind": k})
    saved = skipped = images = later = 0
    due = sorted(_due_documents(targets, docs, now, changed),
                 key=lambda pair: docs.get(pair[0], {}).get("checked", 0))
    metadata = _metadata(due, docs, http, st, now) if due and time.monotonic() - started <= budget_sec else {}
    examined = 0
    for token, it in due:
        d = docs.setdefault(token, {})
        fingerprint = metadata.get(token)
        saved_path = d.get("saved")
        valid = (d.get("fmt") == DOC_FMT and not d.get("error") and saved_path
                 and (raw_dir / saved_path).is_file())
        if (valid and fingerprint and fingerprint == d.get("fingerprint")
                and 0 <= now - d.get("verified_at", 0) < 86400):
            d["checked"] = now
            continue
        if (not fingerprint and valid and len(targets) >= 5
                and 0 <= now - d.get("verified_at", 0) < 21600):
            d["checked"] = now
            continue
        if time.monotonic() - started > budget_sec or examined >= 25:
            later += 1
            continue
        examined += 1
        before = dict(d)
        kind, obj_token, title = it.get("kind", ""), token, it.get("title", "")
        try:
            if kind == "wiki":
                if it.get("obj_token"):
                    kind, obj_token = it.get("obj_type", ""), it["obj_token"]
                else:
                    node = fu.api_get("/wiki/v2/spaces/get_node", {"token": token}, http).get("node") or {}
                    kind, obj_token = node.get("obj_type", ""), node.get("obj_token", "")
                    title = node.get("title", "") or title
            if kind not in KIND_PREFIX:
                d.update(checked=now, title=title, error=f"类型 {kind or '未知'} 暂不支持读取", fmt=DOC_FMT)
                log.info("文档类型暂不支持")
                skipped += 1
                continue
            if (saved_path and not (raw_dir / saved_path).is_file()) or d.get("img_failed") and now - d.get("verified_at", 0) >= 86400:
                d.pop("rev", None)
            n = _read_one(kind, obj_token, token, title, d, st, raw_dir, now, http, fetch)
            d.update(checked=now, verified_at=now, resolved_kind=kind, resolved_token=obj_token)
            if fingerprint and fingerprint[:2] == [obj_token, kind]:
                d["fingerprint"] = fingerprint
            else:
                d.pop("fingerprint", None)
        except (CollectionPaused, BudgetWait):
            docs[token] = before
            raise
        except fu.FeishuError as e:
            d.update(error=str(e)[:200], checked=now, fmt=DOC_FMT)
            log.info("文档读取失败，稍后重试")
            skipped += 1
            continue
        if n is not None:
            saved += 1
            images += n
    msg = f"新存 {saved} 份（图片 {images} 张），读不了 {skipped} 份，共 {len(targets)} 份"
    if later:
        msg += f"，{later} 份留到下一轮"
    if list_err:
        msg += f"；列云文档出错：{list_err}"
    return msg


# ---------- 妙记：聊天和邮件里出现过链接的妙记，存文字记录 ----------

MINUTES_LINK_RE = re.compile(r"https?://[\w.-]*(?:feishu\.cn|larksuite\.com)/minutes/([A-Za-z0-9]{16,})")
MINUTES_NOT_READY = "2091003"  # 还在转写：下一轮采集再试，不等一天


def collect_minutes(st: dict, raw_dir: Path, http=fu.http_json, fetch=fu.http_text, now: float | None = None) -> str:
    """把妙记的文字记录存成 raw/feishu/<日期>/妙记-<ID后6位>.md。存过的不再读；还在转写的下一轮再试，没权限的一天后再试。"""
    now = time.time() if now is None else now
    mins = st.setdefault("minutes", {})
    saved = skipped = 0
    attempted = set()
    for token, src in scan_links(raw_dir, MINUTES_LINK_RE):
        if token in attempted:
            continue  # the same pending transcript may be linked in many conversations
        attempted.add(token)
        m = mins.setdefault(token, {})
        wait = 0 if m.get("error", "").startswith(MINUTES_NOT_READY) else DOC_FAIL_RETRY_SEC
        if m.get("saved") or (now - m.get("checked", 0) < wait and not str(m.get("error", "")).startswith("99991403")):
            continue
        try:
            text = fu.api_get_text(f"/minutes/v1/minutes/{token}/transcript",
                                   {"need_speaker": "true", "need_timestamp": "true", "file_format": "txt"},
                                   http, fetch)
        except fu.FeishuError as e:
            m["checked"] = now
            m["error"] = str(e)[:200]
            skipped += 1
            continue
        day = datetime.fromtimestamp(now).strftime("%Y-%m-%d")
        path = raw_dir / "feishu" / day / f"妙记-{token[-6:]}.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"# 妙记 {token}\n\n- 文字记录，{datetime.fromtimestamp(now):%Y-%m-%d %H:%M} 读取；"
                        f"链接最早出现在 spaces/me/raw/{src.relative_to(raw_dir).as_posix()}\n\n---\n\n{text.strip()}\n", "utf-8")
        m.pop("error", None)
        m["saved"] = path.relative_to(raw_dir).as_posix()
        saved += 1
    return f"新存 {saved} 篇，读不了 {skipped} 篇，共发现 {len(mins)} 个链接"


# ---------- 日程：未来 7 天 ----------

def collect_calendar(raw_dir: Path, http=fu.http_json, now: float | None = None, days: int = 7) -> str:
    """覆盖写 raw/feishu/日程/最近日程.md（日程是当前状态，不是聊天原文，每次以最新为准）。"""
    now = time.time() if now is None else now
    cals = fu.api_post("/calendar/v4/calendars/primary", None, {}, http).get("calendars") or []
    if not cals:
        return "没有主日历"
    cid = cals[0]["calendar"]["calendar_id"]
    start = int(datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0).timestamp())
    events = [e for e in fu.paginate(f"/calendar/v4/calendars/{cid}/events",
                                     {"start_time": str(start), "end_time": str(start + days * 86400), "page_size": 50},
                                     http) if e.get("status") != "cancelled"]

    def when(t: dict) -> tuple[str, str]:
        if t.get("timestamp"):
            dt = datetime.fromtimestamp(int(t["timestamp"]))
            return dt.strftime("%Y-%m-%d"), dt.strftime("%H:%M")
        return t.get("date", ""), "全天"
    rows = []
    for e in events:
        day, t0 = when(e.get("start_time") or {})
        _, t1 = when(e.get("end_time") or {})
        loc = (e.get("location") or {}).get("name", "")
        rows.append((day, t0, f"- {day} {t0}{'–' + t1 if t1 != '全天' else ''} {e.get('summary') or '（无标题）'}"
                              f"{'（' + loc + '）' if loc else ''}"))
    rows.sort()
    path = raw_dir / "feishu" / "日程" / "最近日程.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    body = "\n".join(r[2] for r in rows) or "（这 7 天没有日程）"
    tmp = path.with_suffix(".tmp")
    tmp.write_text(f"# 最近 {days} 天日程（{datetime.fromtimestamp(now):%Y-%m-%d %H:%M} 更新）\n\n{body}\n", "utf-8")
    os.replace(tmp, path)
    return f"{len(rows)} 个"


if __name__ == "__main__":
    sys.exit(main())
