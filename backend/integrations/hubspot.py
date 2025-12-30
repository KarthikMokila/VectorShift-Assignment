# slack.py

from fastapi import Request, HTTPException
import requests
from fastapi.responses import HTMLResponse
from integrations.integration_item import IntegrationItem
import base64, json, secrets
from redis_client import add_key_value_redis, get_value_redis, delete_key_redis
import httpx
import time
import asyncio


# CLIENT_ID = 'XXX'
# CLIENT_SECRET = 'XXX'
CLIENT_ID = 'ac7472fb-7b54-45a1-8c2c-a9d2522be4a0'
CLIENT_SECRET = 'd483c989-aba5-4afb-a205-c6dfd6954300'
REDIRECT_URI = 'http://localhost:8000/integrations/hubspot/oauth2callback'
SCOPE = 'crm.objects.contacts.read'

authorization_url = (
    f"https://app.hubspot.com/oauth/authorize"
    f"?client_id={CLIENT_ID}"
    f"&redirect_uri={REDIRECT_URI}"
    f"&scope={SCOPE}"
)



async def authorize_hubspot(user_id, org_id):
    # TODO
    #define state, encode state, generate url
    state_data = {
        'state': secrets.token_urlsafe(32),
        'user_id': user_id,
        'org_id': org_id
    }
    encoded_state = base64.urlsafe_b64encode(json.dumps(state_data).encode('utf-8')).decode('utf-8')
    auth_url = f'{authorization_url}&state={encoded_state}'

    await add_key_value_redis(
        f"hubspot_state:{org_id}:{user_id}",
        json.dumps(state_data),
        expire=600
    )
    
    return auth_url

async def oauth2callback_hubspot(request: Request):
    # TODO
    if request.query_params.get('error'):
        raise HTTPException(
            status_code=400, 
            detail= request.query_params.get('error description')
        )
    code = request.query_params.get('code')
    encoded_state = request.query_params.get('state')

    if not code or  not encoded_state:
        raise HTTPException(
            status_code=400,
            detail= "Missing code  or state"
        )
    
    state_data= json.loads(
        base64.urlsafe_b64decode(encoded_state).decode('utf-8')
    )

    original_state = state_data.get('state')
    user_id = state_data.get('user_id')
    org_id = state_data.get('org_id')
    saved_state = await get_value_redis(f"hubspot_state:{org_id}:{user_id}")
    

    if not saved_state or original_state != json.loads(saved_state).get('state'):
        raise HTTPException(status_code=400, detail = "State does not match")
    

    async with httpx.AsyncClient() as client:
        response = await client.post(
            'https://api.hubapi.com/oauth/v1/token',
            data={
                'grant_type': 'authorization_code',
                'client_id': CLIENT_ID,
                'client_secret': CLIENT_SECRET,
                'redirect_uri': REDIRECT_URI,
                'code': code,
            },
            headers={
                'Content-Type': 'application/x-www-form-urlencoded',
            }
        )
    
    if response.status_code != 200:
        raise HTTPException(
            status_code=400,
            detail =f"Hubspot token fetch failed {response.text}"
        )
    credentials  = response.json()
    credentials['obtained_at']= int(time.time())

    await asyncio.gather(
        add_key_value_redis(
            f"hubspot_credentials:{org_id}:{user_id}",
            json.dumps(credentials),
            expire=600
        ),
        delete_key_redis(f"hubspot_state:{org_id}:{user_id}")

    )

    close_window_script= """

        <html>
        <script>
            window.close();
        </script>
    </html>

        """
    return HTMLResponse(content= close_window_script)


async def get_hubspot_credentials(user_id, org_id):
    # TODO
    
    credentials = await get_value_redis(f'hubspot_credentials:{org_id}:{user_id}')
    if not credentials:
        raise HTTPException(status_code=400, detail='No credentials found.')
    credentials = json.loads(credentials)
    #await delete_key_redis(f'hubspot_credentials:{org_id}:{user_id}')


    return credentials

async def create_integration_item_metadata_object(response_json):

    # TODO
    properties = response_json.get("properties", {})
    integration_item_metadata = IntegrationItem(
        id=response_json.get('id', None),
        name=properties.get('firstname', '') + ' ' + properties.get('lastname', ''),
    )
    return integration_item_metadata


async def get_items_hubspot(credentials):
    # TODO
    if isinstance(credentials, str):
        credentials = json.loads(credentials)

    access_token = credentials.get("access_token")
    if not  access_token:
        raise HTTPException(status_code= 400, detail= "Missing access token")
    url = "https://api.hubapi.com/crm/v3/objects/contacts"
    headers = {
        'Authorization': f'Bearer {access_token}'
        }
    
    list_of_integration_item_metadata = []
    
    async with httpx.AsyncClient() as client:
        response = await client.get(url, headers = headers)
    
    if response.status_code != 200:
        raise HTTPException(
            status_code=400,
            detail=f"Hubspot fetch items failed {response.text}"
        )
    
    results = response.json().get('results', [])
    for item in results:
        metadata_object = await create_integration_item_metadata_object(item)
        list_of_integration_item_metadata.append(metadata_object)
    
    print(f'list_of_integration_item_metadata: {list_of_integration_item_metadata}')
    return list_of_integration_item_metadata