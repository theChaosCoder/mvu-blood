"""Lets VapourSynth unload the port while threads that used it live on, as editors do that run a script again and again.

Usage: unload.py PLUGIN
It must end with exit code 0 and "ended well". Python itself keeps its core, and with it all plugins, until it ends.
"""
import os, sys, threading
import vapoursynth as vs


class Policy(vs.EnvironmentPolicy):
    """A core for each thread that asks for one."""
    def __init__(self): self.local = threading.local()
    def on_policy_registered(self, api): self.api = api
    def on_policy_cleared(self): pass
    def get_current_environment(self): return getattr(self.local, "env", None)
    def set_environment(self, env): self.local.env, old = env, getattr(self.local, "env", None); return old
    def is_alive(self, env): return True


def work(policy, plugin):
    policy.local.env = env = policy.api.create_environment()
    core = vs.core.core
    core.std.LoadPlugin(plugin)
    src = core.std.BlankClip(width=320, height=240, format=vs.YUV420P8, length=4)
    for fast in (0, 1):
        sup = core.mvub.Super(src, blksize=16, overlap=8, fast=fast)
        clip = core.mvub.Degrain(src, sup, core.mvub.AnalyseMany(sup, radius=1))
        for i in range(4): clip.get_frame(i).close()
    del clip, sup, src, core
    policy.local.env = None
    policy.api.destroy_environment(env)


if __name__ == "__main__":
    policy = Policy()
    vs.register_policy(policy)
    # The first thread ends after its plugin was unloaded, the others also load it again.
    for _ in range(3):
        t = threading.Thread(target=work, args=(policy, os.path.abspath(sys.argv[1])))
        t.start(); t.join()
    work(policy, os.path.abspath(sys.argv[1]))
    print("ended well", flush=True)
