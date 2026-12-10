"""가족: what a member does about the family and their own account, written once for the screen and the chat.

    family.invite          a one-time link for a new member                       (the admin)
    family.invite_cancel   an invitation not used yet is taken back               (the admin)
    family.member_remove   a member can no longer log in; their name is typed     (the admin)
    family.rename_me       one's own name
    family.password        one's own password. Secret: the screen only, never the chat or a model

Joining with a link (POST /join/{token}, routes.py) is not an action: whoever opens the link is not a
member yet. The family's tables are reached through the member's connection (ctx.me has the family's
file attached).

docs/impl/45-assistant-family.md
"""

from __future__ import annotations

import logging

from life.core import auth, config
from life.core import family as family_repo
from life.core.actions import ActionError, Param, action

log = logging.getLogger("life.web")

CHECK_REQUEST = "요청 내용을 확인해 주세요."
NO_MEMBER = "그 구성원을 찾을 수 없어요."
NOT_YOURSELF = "자기 자신은 뺄 수 없어요."
SAME_NAME = "같은 이름이 여럿이에요. 설정 화면에서 골라 주세요."
NO_INVITE = "그 초대를 찾을 수 없어요."
LOCKED_OUT = "여러 번 틀렸어요. 15분 뒤에 다시 시도하세요."
WRONG_PASSWORD = "지금 비밀번호가 맞지 않아요."


def _clean_name(name) -> str:
    try:
        return family_repo.clean_name(name)
    except ValueError as exc:
        raise ActionError(400, str(exc)) from None


# --- family.invite, family.invite_cancel -----------------------------------------------------------


def _describe_invite(ctx, args: dict) -> str:
    return (f"'{_clean_name(args['name'])}'님을 초대하는 링크를 만들어요. "
            f"{family_repo.INVITE_DAYS}일 동안 한 번만 쓸 수 있어요.")


def _invited(ctx, args: dict, result: dict) -> dict:
    """In the chat: the link is said this once (the answer is the only place it is)."""
    return {"text": f"초대 링크를 만들었어요. {result['days']}일 동안 한 번만 쓸 수 있고, 링크는 만든 그때만 보여요.",
            "once": result["url"] or result["path"]}


@action("family.invite", label="새 가족 초대하기", admin_only=True, describe=_describe_invite, outcome=_invited,
        help="관리자가 새 가족을 초대하려 할 때. 한 번만 쓸 수 있는 링크가 만들어지고, 링크를 받은 사람이 "
             "이름과 비밀번호를 직접 정해 들어온다.",
        params={"name": Param("str", "초대할 사람의 이름이나 별명 (1~20자)")})
def invite(ctx, name: str) -> dict:
    """A one-time link for a new member. Only its hash is kept, so the link is in this answer and
    nowhere else: `path` always, `url` when life has a public address (routes.py makes the whole
    address from its request otherwise)."""
    try:
        token = family_repo.create_invite(ctx.me, name, created_by=ctx.member_id)
    except ValueError as exc:
        raise ActionError(400, str(exc)) from None
    path = f"/join/{token}"
    public = config.settings().public_url
    return {"ok": True, "path": path, "url": f"{public.rstrip('/')}{path}" if public else None,
            "days": family_repo.INVITE_DAYS}


def _open_invites(ctx, invite_id: int | None = None, name: str | None = None) -> list[dict]:
    """The invitations meant, among those still open: the one with that number, or every one made
    for that name."""
    invites = family_repo.list_invites(ctx.me)
    if invite_id is not None:
        return [i for i in invites if i["id"] == invite_id]
    if not name:
        raise ActionError(400, CHECK_REQUEST)
    return [i for i in invites if i["name"] == " ".join(name.split())]


def _describe_invite_cancel(ctx, args: dict) -> str:
    found = _open_invites(ctx, **args)
    if not found:
        raise ActionError(404, NO_INVITE)
    count = f" {len(found)}개" if len(found) > 1 else ""
    return f"'{found[0]['name']}' 초대{count}를 취소해요. 보낸 링크는 더 쓸 수 없어요."


@action("family.invite_cancel", label="초대 취소하기", admin_only=True, describe=_describe_invite_cancel,
        help="관리자가 아직 쓰이지 않은 초대를 거둘 때.",
        params={"invite_id": Param("int", "취소할 초대의 번호 (설정 화면이 넣는다)", required=False),
                "name": Param("str", "취소할 초대에 적힌 이름. 번호를 모르면 이름을 적는다", required=False)})
def cancel_invite(ctx, invite_id: int | None = None, name: str | None = None) -> dict:
    """By its number the answer is ok whether or not the invitation was still open (the screen's
    button, pressed twice). By name, an invitation that is not there is a refusal."""
    if invite_id is not None:
        family_repo.cancel_invite(ctx.me, invite_id)
        return {"ok": True}
    found = _open_invites(ctx, name=name)
    if not found:
        raise ActionError(404, NO_INVITE)
    for one in found:
        family_repo.cancel_invite(ctx.me, one["id"])
    return {"ok": True}


# --- family.member_remove --------------------------------------------------------------------------


def _member_meant(ctx, member_id: int | None = None, name: str | None = None) -> dict:
    """The active member meant, by number or by name."""
    if member_id is not None:
        member = family_repo.get_member(ctx.me, member_id)
        if member is None or member["status"] != "active":
            raise ActionError(404, NO_MEMBER)
        return member
    if not name:
        raise ActionError(400, CHECK_REQUEST)
    found = [m for m in family_repo.list_members(ctx.me) if m["name"] == " ".join(name.split())]
    if not found:
        raise ActionError(404, NO_MEMBER)
    if len(found) > 1:
        raise ActionError(400, SAME_NAME)
    return found[0]


def _member_name(ctx, args: dict) -> str:
    """What must be typed to go on: the member's name."""
    return _member_meant(ctx, **args)["name"]


def _describe_remove(ctx, args: dict) -> str:
    member = _member_meant(ctx, **args)
    if member["id"] == ctx.member_id:
        raise ActionError(400, NOT_YOURSELF)
    return f"'{member['name']}'님을 가족에서 빼요. 로그인과 알림이 끊기고, 그 사람의 기록은 남아요."


@action("family.member_remove", label="가족에서 빼기", admin_only=True, confirm="type_name",
        confirm_name=_member_name, describe=_describe_remove,
        help="관리자가 가족 한 사람을 빼려 할 때. 그 사람은 더 로그인할 수 없고 알림도 받지 않는다. "
             "그 사람의 기록과 앱은 남는다.",
        params={"member_id": Param("int", "뺄 사람의 번호 (설정 화면이 넣는다)", required=False),
                "name": Param("str", "뺄 사람의 이름. 번호를 모르면 이름을 적는다", required=False)})
def remove_member(ctx, member_id: int | None = None, name: str | None = None) -> dict:
    """The member can no longer log in and gets no pushes; their file and their apps stay."""
    target = _member_meant(ctx, member_id, name)
    if target["id"] == ctx.member_id:
        raise ActionError(400, NOT_YOURSELF)
    try:
        family_repo.remove_member(ctx.me, target["id"])
    except ValueError as exc:
        raise ActionError(400, str(exc)) from None
    log.info("member %s removed by %s", target["id"], ctx.member_id)
    return {"ok": True}


# --- family.rename_me ------------------------------------------------------------------------------


def _describe_rename(ctx, args: dict) -> str:
    return f"내 이름을 '{_clean_name(args['name'])}'(으)로 바꿔요."


@action("family.rename_me", label="내 이름 바꾸기", describe=_describe_rename,
        help="가족에게 보이는 내 이름을 바꾸고 싶다고 할 때.",
        params={"name": Param("str", "새 이름 (1~20자)")})
def rename_me(ctx, name: str) -> dict:
    try:
        family_repo.rename_member(ctx.me, ctx.member_id, name)
    except ValueError as exc:
        raise ActionError(400, str(exc)) from None
    return {"ok": True, "name": family_repo.get_member(ctx.me, ctx.member_id)["name"]}


# --- family.password -------------------------------------------------------------------------------


def _describe_password(ctx, args: dict) -> str:
    return "비밀번호는 설정 화면의 '계정'에서 직접 바꿔요. 채팅에는 비밀번호를 적지 마세요."


@action("family.password", label="비밀번호 바꾸기", secret=True, where="/settings", describe=_describe_password,
        help="비밀번호를 바꾸고 싶다고 할 때. 채팅에서는 하지 않는다: 비밀번호를 묻지도 받아 적지도 말고 "
             "설정 화면의 '계정'으로 안내한다.",
        params={"passwords": Param("object", "{current: 지금 비밀번호, password: 새 비밀번호}. 설정 화면만 넣는다",
                                   required=False)})
def change_password(ctx, passwords: dict | None = None) -> dict:
    """A new password for ctx's member. Every session of theirs ends (routes.py gives the device that
    asked a new cookie).

    The two passwords come in one object so that they arrive as they were typed (a str argument is
    trimmed). Wrong guesses of the present password count against the member, and against the
    address the request came from when routes.py put it on its Ctx (`ctx.address`; nothing a caller
    sends is taken for it): five in 15 minutes and the door stays shut, as at the login.
    """
    passwords = passwords if isinstance(passwords, dict) else {}
    current, new = passwords.get("current"), passwords.get("password")
    if not isinstance(current, str) or not isinstance(new, str):
        raise ActionError(400, CHECK_REQUEST)
    doors = [door for door in (getattr(ctx, "address", None), f"member:{ctx.member_id}") if door]
    if any(auth.is_locked_out(door) for door in doors):
        raise ActionError(429, LOCKED_OUT)
    if not auth.check_password(ctx.me, current, ctx.member_id):
        for door in doors:
            auth.record_failure(door)
        raise ActionError(400, WRONG_PASSWORD)
    try:
        auth.set_password(ctx.me, new, ctx.member_id)
    except ValueError as exc:
        raise ActionError(400, str(exc)) from None
    return {"ok": True}
