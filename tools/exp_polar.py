# 模型能不能分开「对立」与「同义」：拿 scope 档失手的真实词对量一遍
import numpy as np, onnxruntime as ort
from tokenizers import Tokenizer

MODEL = r'F:\Temp\mb_svc\models'
PAIRS = [
    # (左边, 右边, 该不该当成一回事, 出处)
    (u'我家', u'爸妈家', '分开', 'S01/S02：问「我家」，顶上来「爸妈家的」'),
    (u'我家', u'公司', '分开', 'S04：问「我自己的体检」，顶上来「公司体检」'),
    (u'我自己的体检', u'公司体检', '分开', 'S04 原话'),
    (u'我家的路由器', u'爸妈家的路由器', '分开', 'S01 原话'),
    (u'我家的扫地机', u'爸妈家的扫地机', '分开', 'S02 原话'),
    (u'到达时间', u'离开时间', '分开', '归一化实验里被并成一簇'),
    (u'上午十点', u'早上七点半', '分开', 'S02：改时间前后'),
    (u'容量', u'可用容量', '合并', '归一化实验里同簇'),
    (u'存放位置', u'放置位置', '合并', '归一化实验里同簇'),
    (u'改时原因', u'改期原因', '合并', '归一化实验里同簇'),
    (u'定时时长', u'时长', '合并', '归一化实验里同簇'),
    (u'冗余', u'备份份数', '合并', '文档里举的「该合并」例子'),
]

tok = Tokenizer.from_file(MODEL + r'\tokenizer.json')
tok.enable_truncation(max_length=32)
tok.enable_padding(length=None, pad_id=0, pad_token='[PAD]')
texts = []
for a, b, _, _ in PAIRS:
    texts += [a, b]
enc = tok.encode_batch(texts)
ids = np.array([e.ids for e in enc], dtype=np.int64)
mask = np.array([e.attention_mask for e in enc], dtype=np.int64)

so = ort.SessionOptions(); so.log_severity_level = 3
sess = ort.InferenceSession(MODEL + r'\model_quantized.onnx', so, providers=['CPUExecutionProvider'])
names = [i.name for i in sess.get_inputs()]
feed = {'input_ids': ids, 'attention_mask': mask}
if 'token_type_ids' in names:
    feed['token_type_ids'] = np.zeros_like(ids)
out = sess.run(None, feed)[0]
v = out[:, 0, :]
v = v / np.linalg.norm(v, axis=1, keepdims=True)

rows = []
for i, (a, b, kind, src) in enumerate(PAIRS):
    s = float(v[2 * i] @ v[2 * i + 1])
    rows.append((kind, s, a, b, src))

print('%-4s %6s  %-14s %-14s %s' % ('该', '相似度', '左', '右', '出处'))
for kind, s, a, b, src in rows:
    print('%-4s %6.3f  %-14s %-14s %s' % (kind, s, a, b, src))

sep = [s for k, s, *_ in rows if k == '分开']
mer = [s for k, s, *_ in rows if k == '合并']
print('\n「该分开」%d 对：最小 %.3f 中位 %.3f 最大 %.3f' % (len(sep), min(sep), float(np.median(sep)), max(sep)))
print('「该合并」%d 对：最小 %.3f 中位 %.3f 最大 %.3f' % (len(mer), min(mer), float(np.median(mer)), max(mer)))
