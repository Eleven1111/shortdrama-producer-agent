#!/usr/bin/env python3
"""渲染适配层：把「提交一段 prompt → 拿到一个视频文件」这件事收敛到一个接口。

提供五种后端：
  dry      —— 不调任何 API，产出占位结果。用于验证整条管道跑通（默认）。
  ark      —— 火山方舟 Seedance（环境变量 ARK_API_KEY）。
  omni     —— Gemini Omni 1.2 Flash 本地 CLI 桥（环境变量 OMNI_GENERATE_SCRIPT，默认 360p 预览）。
  h3       —— MiniMax H3 Colab CLI 桥（环境变量 H3_RENDER_SCRIPT，默认 L4 GPU）。
  manual   —— 人工在平台粘 prompt、把成片放进 out/videos/<job_id>.mp4，脚本负责登记与校验。

刻意不内置任何绕过鉴权的路径。没有凭据就用 manual —— 慢，但不滥用他人配额。
"""
import hashlib, json, os, shutil, subprocess, sys, tempfile, time, urllib.request

ARK_ENDPOINT = 'https://ark.cn-beijing.volces.com/api/v3/contents/generations/tasks'


class RenderError(RuntimeError):
    pass


def write_json(path, value):
    """Replace a checkpoint only after the complete JSON has been flushed."""
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8',
                                     dir=os.path.dirname(path), delete=False) as f:
        tmp = f.name
        try:
            json.dump(value, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.unlink(tmp)


def _job_id(prompt, tag, config=None):
    payload = json.dumps([prompt, config], sort_keys=True).encode('utf-8') if config else prompt.encode('utf-8')
    return '%s-%s' % (tag, hashlib.sha256(payload).hexdigest()[:16])


def render_dry(prompt, tag, outdir, **kw):
    """不出片，只登记。用于验证管道结构、用例覆盖、盲测映射是否正确。"""
    jid = _job_id(prompt, tag)
    return {'job_id': jid, 'backend': 'dry', 'status': 'skipped',
            'video': None, 'prompt_len': len(prompt),
            'note': 'dry-run：未渲染，管道结构验证用'}


def render_ark(prompt, tag, outdir, model, ratio, duration, poll_interval=10, timeout=900):
    """Submit once, checkpoint the task ID, and resume polling on the next run."""
    key = os.environ.get('ARK_API_KEY')
    if not key:
        raise RenderError('缺少 ARK_API_KEY')

    config = {'model': model, 'ratio': ratio, 'duration': duration}
    jid = _job_id(prompt, tag, config)
    journal_dir = os.path.join(outdir, 'ark-tasks')
    os.makedirs(journal_dir, exist_ok=True)
    checkpoint = os.path.join(journal_dir, jid + '.json')
    base = {'job_id': jid, 'backend': 'ark', 'config': config, 'video': None}
    headers = {'Authorization': 'Bearer %s' % key}

    if os.path.exists(checkpoint):
        with open(checkpoint, encoding='utf-8') as f:
            saved = json.load(f)
        task_id = saved.get('task_id')
        if not task_id:
            raise RenderError('提交状态未知，请在方舟控制台核对后恢复任务：%s' % checkpoint)
        if saved['status'] in ('failed', 'cancelled', 'expired'):
            return saved
        if saved['status'] == 'ok' and os.path.isfile(saved['video']):
            return saved
    else:
        # A lost POST response does not establish that the server rejected the request.
        # Reserve the slot before POST so a retry cannot create a second paid task.
        write_json(checkpoint, {**base, 'status': 'submitting'})
        body = json.dumps({**config, 'content': [{'type': 'text', 'text': prompt}]}).encode('utf-8')
        req = urllib.request.Request(ARK_ENDPOINT, data=body, method='POST', headers={
            **headers, 'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=60) as response:
            task_id = json.load(response).get('id')
        if not task_id:
            raise RenderError('提交响应缺少任务 ID，请核对方舟控制台：%s' % checkpoint)
        write_json(checkpoint, {**base, 'status': 'submitted', 'task_id': task_id})

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        req = urllib.request.Request('%s/%s' % (ARK_ENDPOINT, task_id), headers=headers)
        with urllib.request.urlopen(req, timeout=60) as response:
            task = json.load(response)
        status = task.get('status')
        if status == 'succeeded':
            url = (task.get('content') or {}).get('video_url')
            if not url:
                raise RenderError('任务成功但无 video_url：%s' % task_id)
            path = os.path.join(outdir, 'videos', '%s.mp4' % jid)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            # Publish only a complete download. A retry reuses the remote task.
            with urllib.request.urlopen(url, timeout=60) as source, open(path + '.part', 'wb') as target:
                shutil.copyfileobj(source, target)
            os.replace(path + '.part', path)
            result = {**base, 'status': 'ok', 'video': path, 'task_id': task_id,
                      'reported': {k: task[k] for k in config if k in task}}
            write_json(checkpoint, result)
            return result
        if status in ('failed', 'cancelled', 'expired'):
            result = {**base, 'status': status, 'task_id': task_id, 'error': task.get('error')}
            write_json(checkpoint, result)
            return result
        time.sleep(poll_interval)
    raise RenderError('轮询超时（%ds）task_id=%s；重跑会继续查询' % (timeout, task_id))


def render_manual(prompt, tag, outdir, **kw):
    """人工渲染：脚本只登记 prompt 与期望落盘路径，成片由人放进去。

    重跑时若文件已存在则标记 ok —— 支持分批人工补齐。
    """
    jid = _job_id(prompt, tag, kw or None)
    path = os.path.join(outdir, 'videos', '%s.mp4' % jid)
    prompt_path = os.path.join(outdir, 'prompts', '%s.txt' % jid)
    os.makedirs(os.path.dirname(prompt_path), exist_ok=True)
    with open(prompt_path, 'w', encoding='utf-8') as f:
        f.write(prompt)
    exists = os.path.exists(path)
    return {'job_id': jid, 'backend': 'manual',
            'status': 'ok' if exists else 'awaiting_human',
            'video': path if exists else None,
            'prompt_file': prompt_path,
            'note': None if exists else '请把成片保存为 %s' % path}


def render_omni(prompt, tag, outdir, ratio='9:16', duration=10, resolution='360p',
                generate_script=None, **kw):
    """Gemini Omni 1.2 Flash CLI 桥（原子检查点防重复付费提交）。"""
    script = generate_script or os.environ.get('OMNI_GENERATE_SCRIPT')
    if not script or not os.path.isfile(script):
        raise RenderError('缺少 OMNI_GENERATE_SCRIPT（指向 gemini-omni-flash-api 的 generate_video.py）')
    if not os.environ.get('GEMINI_API_KEY'):
        raise RenderError('缺少 GEMINI_API_KEY')

    config = {'ratio': ratio, 'duration': int(duration), 'resolution': resolution}
    jid = _job_id(prompt, tag, config)
    journal_dir = os.path.join(outdir, 'omni-tasks')
    os.makedirs(journal_dir, exist_ok=True)
    checkpoint = os.path.join(journal_dir, jid + '.json')
    out_video = os.path.join(outdir, 'videos', '%s.mp4' % jid)
    base = {'job_id': jid, 'backend': 'omni', 'config': config, 'video': None}

    if os.path.exists(checkpoint):
        with open(checkpoint, encoding='utf-8') as f:
            saved = json.load(f)
        if saved.get('status') == 'ok' and saved.get('video') and os.path.isfile(saved['video']):
            return saved
        if saved.get('status') == 'submitting':
            raise RenderError('上次 Omni 提交状态未知，请人工核对后再清理检查点：%s' % checkpoint)

    os.makedirs(os.path.dirname(out_video), exist_ok=True)
    write_json(checkpoint, {**base, 'status': 'submitting'})
    cmd = [
        sys.executable, script, prompt,
        '--aspect-ratio', ratio, '--duration', str(int(duration)),
        '--resolution', resolution, '--output', out_video,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not os.path.isfile(out_video):
        res = {**base, 'status': 'failed', 'error': (proc.stderr or proc.stdout).strip()[:400]}
        write_json(checkpoint, res)
        return res
    res = {**base, 'status': 'ok', 'video': out_video}
    write_json(checkpoint, res)
    return res


def render_h3(prompt, tag, outdir, image=None, duration=10, gpu='L4',
              render_script=None, **kw):
    """MiniMax H3 Colab CLI 桥（原子检查点防重复付费提交）。"""
    script = render_script or os.environ.get('H3_RENDER_SCRIPT')
    if not script or not os.path.isfile(script):
        raise RenderError('缺少 H3_RENDER_SCRIPT（指向 h3_render.py）')
    if not image or not os.path.isfile(image):
        raise RenderError('MiniMax H3 Ref2VA 需要存在的 --image 参考图路径')

    config = {'image': os.path.basename(image), 'duration': int(duration), 'gpu': gpu}
    jid = _job_id(prompt, tag, config)
    journal_dir = os.path.join(outdir, 'h3-tasks')
    os.makedirs(journal_dir, exist_ok=True)
    checkpoint = os.path.join(journal_dir, jid + '.json')
    out_video = os.path.join(outdir, 'videos', '%s.mp4' % jid)
    prompt_file = os.path.join(outdir, 'prompts', '%s.txt' % jid)
    base = {'job_id': jid, 'backend': 'h3', 'config': config, 'video': None}

    if os.path.exists(checkpoint):
        with open(checkpoint, encoding='utf-8') as f:
            saved = json.load(f)
        if saved.get('status') == 'ok' and saved.get('video') and os.path.isfile(saved['video']):
            return saved
        if saved.get('status') == 'submitting':
            raise RenderError('上次 H3 提交状态未知，请核对 Colab 会话后再清理检查点：%s' % checkpoint)

    os.makedirs(os.path.dirname(out_video), exist_ok=True)
    os.makedirs(os.path.dirname(prompt_file), exist_ok=True)
    with open(prompt_file, 'w', encoding='utf-8') as f:
        f.write(prompt)
    write_json(checkpoint, {**base, 'status': 'submitting'})
    cmd = [
        sys.executable, script,
        '--image', image, '--prompt', prompt_file,
        '--out', out_video, '--seconds', str(int(duration)), '--gpu', gpu,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if proc.returncode != 0 or not os.path.isfile(out_video):
        res = {**base, 'status': 'failed', 'error': (proc.stderr or proc.stdout).strip()[:400]}
        write_json(checkpoint, res)
        return res
    res = {**base, 'status': 'ok', 'video': out_video}
    write_json(checkpoint, res)
    return res


BACKENDS = {
    'dry': render_dry,
    'ark': render_ark,
    'omni': render_omni,
    'h3': render_h3,
    'manual': render_manual,
}


def render(prompt, tag, outdir, backend='dry', **kw):
    fn = BACKENDS.get(backend)
    if not fn:
        raise RenderError('未知后端 %r，可选：%s' % (backend, ', '.join(BACKENDS)))
    return fn(prompt, tag, outdir, **kw)
