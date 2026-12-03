import json
from pathlib import Path
import sys
import time
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'tests'))
import compare_models as benchmark

root = benchmark.ROOT
original = json.loads((root / 'build/benchmark/results.json').read_text())
model = original['models']['zenz-v2.5-medium-Q5_K_M']
rows = [(context, row) for context, run in model['runs'].items() for row in run['rows']
        if any(row['hit_limit']) or any(row['errors'])]
assert rows
results = []
with benchmark.llama_server(
    root / 'build/runtime/bin/llama-server',
    root / 'build/models/zenz-v2.5-medium-Q5_K_M.gguf',
    prefix='probe-',
) as request:
    for context, row in rows:
        started = time.perf_counter()
        payload = {
            'prompt': benchmark.prompt_for('zenz-v2', row['context'], row['reading'], int(context)),
            'n_predict': 256, 'temperature': 0, 'top_k': 1, 'top_p': 1,
            'cache_prompt': True, 'stream': False,
            'stop': [chr(0xee00+i) for i in range(16)] + ['\n','\r']}
        try:
            response = request('/completion', payload)
        except HTTPError as error:
            response = {'content': '', 'stop_type': 'error',
                        'error': f'{error.code}: {error.read().decode()}'}
        result = {'context_chars': int(context), 'id': row['id'], 'output': response['content'],
            'previous_output': row['outputs'][0], 'expected': row['expected'],
            'elapsed_ms': round((time.perf_counter()-started)*1000, 2),
            'stop_type': response['stop_type'],
            'error': response.get('error', ''),
            'nfkc_correct': benchmark.matches(response['content'], row['expected'], True)}
        results.append(result)
        print(result, flush=True)
    (root/'build/benchmark/medium-long-output.json').write_text(
        json.dumps({'n_predict':256,'results':results}, ensure_ascii=False, indent=2)+'\n')
