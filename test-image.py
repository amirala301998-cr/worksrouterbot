import os
from openai import OpenAI

client = OpenAI(
    base_url="https://api.worksrouter.com/v1",
    api_key=os.environ["WORKSROUTER_API_KEY"],
)

resp = client.images.generate(
    model="gpt-image-2.5",
    prompt="A departure board at night"
)

print(resp.data[0].url)￼Enter
