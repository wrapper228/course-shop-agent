"""A minimal OpenAI-compatible client, including token accounting."""

from dataclasses import dataclass
import json
import os
import urllib.error
import urllib.request


class ModelError(RuntimeError):
    pass


@dataclass(frozen=True)
class Completion:
    text: str
    prompt_tokens: int | None
    output_tokens: int | None
    finish_reason: str | None


@dataclass(frozen=True)
class Model:
    url: str
    name: str
    key: str = ''

    @classmethod
    def from_env(cls):
        return cls(os.getenv('SHOP_LLM_URL', 'http://127.0.0.1:8081/v1'),
                   os.getenv('SHOP_LLM_MODEL', 'shop-qwen'), os.getenv('SHOP_LLM_KEY', ''))

    def chat(self, messages, *, seed=1, max_tokens=170, temperature=0.15, json_mode=True):
        body = dict(model=self.name, messages=messages, temperature=temperature,
                    seed=seed, max_tokens=max_tokens, stream=False)
        if json_mode:
            body['response_format'] = {'type': 'json_object'}
        headers = {'Content-Type': 'application/json'}
        if self.key:
            headers['Authorization'] = f'Bearer {self.key}'
        request = urllib.request.Request(self.url.rstrip('/') + '/chat/completions',
                                         data=json.dumps(body).encode(), headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=35) as response:
                data = json.load(response)
            choice = data['choices'][0]
            usage = data.get('usage') or {}
            return Completion(choice['message'].get('content') or '', usage.get('prompt_tokens'),
                              usage.get('completion_tokens'), choice.get('finish_reason'))
        except urllib.error.HTTPError as error:
            raise ModelError(f'HTTP {error.code}') from None
        except (OSError, ValueError, KeyError, IndexError, TypeError) as error:
            raise ModelError(type(error).__name__) from None
