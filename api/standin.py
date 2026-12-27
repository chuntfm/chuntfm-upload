"""Stand-in for the second server: an SFTP server in this process that sees only one folder."""

from pathlib import Path

import asyncssh

FOLDERS = ("incoming", "queue", "status", "revoked", "jingles", "alerts", "requests", "decisions")


class Server(asyncssh.SFTPServer):
    """An SFTP server that reports the free space which the stand-in was given."""

    def __init__(self, channel, stand_in: "StandIn"):
        super().__init__(channel, chroot=str(stand_in.root).encode())
        self.stand_in = stand_in

    def statvfs(self, path):
        blocks = self.stand_in.free_bytes // 4096
        return asyncssh.SFTPVFSAttrs(bsize=4096, frsize=4096, blocks=blocks, bfree=blocks, bavail=blocks)


class StandIn:
    """root is what the client sees. The keys are written to the folder access."""

    def __init__(self, root: Path, access: Path):
        self.root = root
        self.access = access
        self.port = 0
        self.free_bytes = 25_000_000_000
        self.connections: list[asyncssh.SSHServerConnection] = []
        for name in FOLDERS:
            (root / name).mkdir(parents=True, exist_ok=True)
        access.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.host_key = asyncssh.generate_private_key("ssh-ed25519")
        client_key = asyncssh.generate_private_key("ssh-ed25519")
        client_key.write_private_key(str(access / "client"))
        (access / "client").chmod(0o600)
        client_key.write_public_key(str(access / "authorized"))

    async def start(self) -> None:
        stand_in = self

        class Connections(asyncssh.SSHServer):
            def connection_made(self, conn):
                stand_in.connections.append(conn)

        self.listener = await asyncssh.listen(
            "127.0.0.1", self.port, server_factory=Connections, server_host_keys=[self.host_key], config=None,
            authorized_client_keys=str(self.access / "authorized"), password_auth=False, kbdint_auth=False,
            sftp_factory=lambda channel: Server(channel, self),
        )
        self.port = self.listener.get_port()
        public = self.host_key.export_public_key().decode()
        (self.access / "known_hosts").write_text(f"[127.0.0.1]:{self.port} {public}")

    def cut(self) -> None:
        """Breaks all connections at once."""
        for connection in self.connections:
            connection.abort()
        self.connections.clear()

    async def stop(self) -> None:
        self.listener.close()
        self.cut()
        await self.listener.wait_closed()

    def settings(self) -> dict:
        return {
            "sftp_host": "127.0.0.1", "sftp_port": self.port, "sftp_user": "upload",
            "sftp_key_file": self.access / "client", "sftp_known_hosts": self.access / "known_hosts",
        }
