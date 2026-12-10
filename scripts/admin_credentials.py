"""Single administrator credential, private persistent salted password hash."""
import hashlib
import hmac
import json
import os
from pathlib import Path
import secrets
import tempfile
import threading

ITERATIONS = 600_000

def valid_new(password):
    return (isinstance(password,str) and 16<=len(password)<=128
            and len(password.encode("utf-8"))<=512
            and not any(ord(c)<32 or ord(c)==127 for c in password))

def derive(password,salt):
    return hashlib.pbkdf2_hmac("sha256",password.encode("utf-8"),salt,ITERATIONS)

class Credentials:
    def __init__(self,path,bootstrap=""):
        self.path=Path(path)
        self.lock=threading.RLock()
        if self.path.exists():
            data=json.loads(self.path.read_text())
            if data.get("version")!=1 or data.get("iterations")!=ITERATIONS:
                raise ValueError("Invalid stored credential")
            self.salt=bytes.fromhex(data["salt"])
            self.digest=bytes.fromhex(data["hash"])
            if len(self.salt)!=32 or len(self.digest)!=32:
                raise ValueError("Invalid stored credential")
        else:
            if not valid_new(bootstrap):
                raise ValueError("Initial administrator password required")
            self._save(bootstrap)

    def _save(self,password):
        salt=secrets.token_bytes(32)
        digest=derive(password,salt)
        fd,name=tempfile.mkstemp(prefix=".credential-",dir=self.path.parent)
        tmp=Path(name)
        try:
            with os.fdopen(fd,"w") as stream:
                os.fchmod(stream.fileno(),0o600)
                json.dump({"version":1,"iterations":ITERATIONS,"salt":salt.hex(),"hash":digest.hex()},stream)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp,self.path)
            self.salt,self.digest=salt,digest
            fd=os.open(self.path.parent,os.O_RDONLY|os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            tmp.unlink(missing_ok=True)

    def verify(self,password):
        if not valid_new(password):
            return False
        with self.lock:
            return hmac.compare_digest(derive(password,self.salt),self.digest)

    def change(self,current,new):
        if not valid_new(new):
            raise ValueError("Password baru minimal 16 dan maksimal 128 karakter")
        with self.lock:
            if not self.verify(current):
                raise ValueError("Password lama salah")
            if hmac.compare_digest(current.encode("utf-8"),new.encode("utf-8")):
                raise ValueError("Password baru harus berbeda")
            self._save(new)
