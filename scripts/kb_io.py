"""同卷操作的撤销记录。只撤销本次成功的步骤，不删除预先存在的文件。"""

from contextlib import ExitStack


def ensure_free(path):
    if path.exists() or path.is_symlink():
        raise FileExistsError(f"目标已存在：{path}")


def move(source, target):
    ensure_free(target)
    source.rename(target)


class Changes(ExitStack):
    def mkdir(self, path):
        if path.is_symlink():
            raise ValueError(f"拒绝写入符号链接目录：{path}")
        if not path.is_dir():
            self.mkdir(path.parent)
            path.mkdir()
            self.callback(path.rmdir)

    def create(self, path, data):
        with path.open("xb") as f:
            self.callback(path.unlink)
            f.write(data)

    def move(self, source, target):
        move(source, target)
        self.callback(move, target, source)

    def __exit__(self, kind, value, tb):
        if kind is None:
            self.pop_all()
        try:
            return super().__exit__(kind, value, tb)
        except BaseException as exc:
            raise RuntimeError(f"回滚未完成，请保留现场并核对备份：{exc}") from exc
