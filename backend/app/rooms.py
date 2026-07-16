"""WebSocket room manager: one room per interview, roles = consultant / client."""
import json

from fastapi import WebSocket


class Room:
    def __init__(self, iid: str):
        self.iid = iid
        self.members: dict[WebSocket, dict] = {}  # ws -> {role, name}

    async def broadcast(self, message: dict, *, exclude: WebSocket | None = None):
        data = json.dumps(message, ensure_ascii=False)
        dead = []
        for ws in list(self.members):
            if ws is exclude:
                continue
            try:
                await ws.send_text(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.members.pop(ws, None)

    def roles_online(self) -> dict:
        counts = {"consultant": 0, "client": 0}
        for info in self.members.values():
            counts[info.get("role", "client")] = counts.get(info.get("role", "client"), 0) + 1
        return counts


class RoomManager:
    def __init__(self):
        self.rooms: dict[str, Room] = {}

    def room(self, iid: str) -> Room:
        if iid not in self.rooms:
            self.rooms[iid] = Room(iid)
        return self.rooms[iid]

    def join(self, iid: str, ws: WebSocket, role: str, name: str) -> Room:
        r = self.room(iid)
        r.members[ws] = {"role": role, "name": name}
        return r

    def leave(self, iid: str, ws: WebSocket):
        r = self.rooms.get(iid)
        if r:
            r.members.pop(ws, None)
            if not r.members:
                self.rooms.pop(iid, None)


ROOMS = RoomManager()
