import json
from channels.generic.websocket import AsyncWebsocketConsumer
from channels.db import database_sync_to_async
from django.utils import timezone
from django.contrib.auth.models import User
from .models import Room, Message, UserProfile


ONLINE_USERS = {}


class ChatConsumer(AsyncWebsocketConsumer):

    async def connect(self):
        self.room_name = self.scope['url_route']['kwargs']['room_name']
        self.room_group_name = f'chat_{self.room_name}'
        self.presence_group = f'presence_{self.room_name}'
        self.user = self.scope['user']

        if not self.user.is_authenticated:
            await self.close(code=4001)
            return

        await self.channel_layer.group_add(self.room_group_name, self.channel_name)
        await self.channel_layer.group_add(self.presence_group, self.channel_name)
        await self.accept()

        ONLINE_USERS.setdefault(self.room_name, set()).add(self.user.id)
        await self.update_last_seen()

        await self.mark_delivered()
        await self.mark_read()

        history = await self.get_old_messages()
        await self.send(text_data=json.dumps({
            'type': 'history',
            'messages': history,
        }))

        await self.broadcast_presence()
        await self.send_online_list()

        await self.channel_layer.group_send(self.room_group_name, {
            'type': 'tick_update', 'action': 'delivered', 'reader': self.user.username,
        })
        await self.channel_layer.group_send(self.room_group_name, {
            'type': 'tick_update', 'action': 'read', 'reader': self.user.username,
        })

        await self.channel_layer.group_send(
            f'user_{self.user.id}',
            {'type': 'unread_update', 'room': self.room_name, 'count': 0}
        )

    async def disconnect(self, close_code):
        if hasattr(self, 'room_name'):
            users = ONLINE_USERS.get(self.room_name, set())
            users.discard(self.user.id)
            if not users:
                ONLINE_USERS.pop(self.room_name, None)

            await self.update_last_seen()
            await self.broadcast_presence()

            if hasattr(self, 'room_group_name'):
                await self.channel_layer.group_discard(self.room_group_name, self.channel_name)
            if hasattr(self, 'presence_group'):
                await self.channel_layer.group_discard(self.presence_group, self.channel_name)

    async def receive(self, text_data=None, bytes_data=None):
        if not text_data:
            return
        try:
            data = json.loads(text_data)
        except json.JSONDecodeError:
            return

        msg_type = data.get('msg_type', 'text')

        if msg_type == 'text':
            text = data.get('message', '').strip()
            if not text:
                return
            payload = await self.save_text(text)
            await self.channel_layer.group_send(self.room_group_name, {
                'type': 'chat_message', **payload,
            })

        elif msg_type == 'file':
            url = data.get('file_url', '')
            ftype = data.get('file_type', 'file')
            fname = data.get('file_name', '')
            if not url:
                return
            payload = await self.save_file(url, ftype, fname)
            await self.channel_layer.group_send(self.room_group_name, {
                'type': 'chat_message', **payload,
            })

        elif msg_type == 'seen':
            await self.mark_read()
            await self.channel_layer.group_send(self.room_group_name, {
                'type': 'tick_update', 'action': 'read', 'reader': self.user.username,
            })
            await self.channel_layer.group_send(
                f'user_{self.user.id}',
                {'type': 'unread_update', 'room': self.room_name, 'count': 0}
            )

        elif msg_type == 'typing':
            await self.channel_layer.group_send(self.room_group_name, {
                'type': 'typing_update',
                'username': self.user.username,
                'is_typing': data.get('is_typing', False),
            })

        # 🔥 Delete for me
        elif msg_type == 'delete_for_me':
            msg_id = data.get('message_id')
            if msg_id:
                await self.delete_for_me(msg_id)
                await self.send(text_data=json.dumps({
                    'type': 'message_deleted_for_me',
                    'message_id': msg_id,
                }))

        # 🔥 Delete for everyone
        elif msg_type == 'delete_for_everyone':
            msg_id = data.get('message_id')
            if msg_id:
                success = await self.delete_for_everyone(msg_id)
                if success:
                    await self.channel_layer.group_send(self.room_group_name, {
                        'type': 'message_deleted_for_everyone',
                        'message_id': msg_id,
                    })

    # ---------- Message handlers ----------

    async def chat_message(self, event):
        await self.send(text_data=json.dumps({
            'type': 'message',
            'username': event['username'],
            'message': event.get('message', ''),
            'file_url': event.get('file_url', ''),
            'file_type': event.get('file_type', ''),
            'file_name': event.get('file_name', ''),
            'timestamp': event['timestamp'],
            'message_id': event.get('message_id'),
            'delivered': event.get('delivered', False),
            'is_read': event.get('is_read', False),
            'deleted': event.get('deleted', False),
            'is_mine': event.get('is_mine', False),
        }))

    async def tick_update(self, event):
        await self.send(text_data=json.dumps({
            'type': 'tick_update',
            'action': event['action'],
            'reader': event['reader'],
        }))

    async def unread_update(self, event):
        await self.send(text_data=json.dumps({
            'type': 'unread_update',
            'room': event['room'],
            'count': event['count'],
        }))

    async def presence_update(self, event):
        await self.send(text_data=json.dumps({
            'type': 'presence_update',
            'online': event['online'],
        }))

    async def typing_update(self, event):
        await self.send(text_data=json.dumps({
            'type': 'typing_update',
            'username': event['username'],
            'is_typing': event['is_typing'],
        }))

    async def message_deleted_for_everyone(self, event):
        await self.send(text_data=json.dumps({
            'type': 'message_deleted_for_everyone',
            'message_id': event['message_id'],
        }))

    # ---------- Delete handlers ----------

    @database_sync_to_async
    def delete_for_me(self, message_id):
        try:
            msg = Message.objects.get(id=message_id)
            msg.deleted_for.add(self.user)
        except Message.DoesNotExist:
            pass

    @database_sync_to_async
    def delete_for_everyone(self, message_id):
        try:
            msg = Message.objects.get(id=message_id)
            if msg.user.id != self.user.id:
                return False
            msg.deleted_for_everyone = True
            msg.content = '🚫 This message was deleted'
            msg.file = None
            msg.file_type = ''
            msg.save()
            return True
        except Message.DoesNotExist:
            return False

    # ---------- Presence helpers ----------

    async def broadcast_presence(self):
        online = await self.get_online_users_with_last_seen()
        await self.channel_layer.group_send(self.presence_group, {
            'type': 'presence_update',
            'online': online,
        })

    async def send_online_list(self):
        online = await self.get_online_users_with_last_seen()
        await self.send(text_data=json.dumps({
            'type': 'presence_update',
            'online': online,
        }))

    @database_sync_to_async
    def get_online_users_with_last_seen(self):
        room_users = ONLINE_USERS.get(self.room_name, set())
        data = []
        for u in User.objects.all():
            if u.id == self.user.id:
                continue
            profile, _ = UserProfile.objects.get_or_create(user=u)
            is_online = u.id in room_users
            last_seen = '' if is_online else timezone.localtime(profile.last_seen).strftime('%I:%M %p')
            data.append({
                'id': u.id,
                'username': u.username,
                'online': is_online,
                'last_seen': last_seen,
            })
        return data

    @database_sync_to_async
    def update_last_seen(self):
        profile, _ = UserProfile.objects.get_or_create(user=self.user)
        profile.save()

    # ---------- DB helpers ----------

    @database_sync_to_async
    def save_text(self, text):
        room, _ = Room.objects.get_or_create(name=self.room_name)
        msg = Message.objects.create(
            room=room, user=self.user, content=text,
            delivered=False, is_read=False,
        )
        return {
            'username': self.user.username,
            'message': text,
            'file_url': '', 'file_type': '', 'file_name': '',
            'timestamp': timezone.localtime(msg.timestamp).strftime('%I:%M %p'),
            'message_id': msg.id,
            'delivered': False,
            'is_read': False,
            'deleted': False,
            'is_mine': True,
        }

    @database_sync_to_async
    def save_file(self, url, ftype, fname):
        room, _ = Room.objects.get_or_create(name=self.room_name)
        msg = Message.objects.create(
            room=room, user=self.user, content=fname,
            file=url, file_type=ftype, delivered=False, is_read=False,
        )
        return {
            'username': self.user.username,
            'message': fname,
            'file_url': msg.file.url,
            'file_type': ftype,
            'file_name': fname,
            'timestamp': timezone.localtime(msg.timestamp).strftime('%I:%M %p'),
            'message_id': msg.id,
            'delivered': False,
            'is_read': False,
            'deleted': False,
            'is_mine': True,
        }

    @database_sync_to_async
    def mark_delivered(self):
        room, _ = Room.objects.get_or_create(name=self.room_name)
        room.messages.exclude(user=self.user).filter(delivered=False).update(delivered=True)

    @database_sync_to_async
    def mark_read(self):
        room, _ = Room.objects.get_or_create(name=self.room_name)
        room.messages.exclude(user=self.user).filter(is_read=False).update(
            is_read=True, delivered=True
        )

    @database_sync_to_async
    def get_old_messages(self):
        room, _ = Room.objects.get_or_create(name=self.room_name)
        msgs = room.messages.select_related('user').exclude(
            deleted_for=self.user
        ).order_by('timestamp')[:100]

        return [
            {
                'username': m.user.username,
                'message': '🚫 This message was deleted' if m.deleted_for_everyone else m.content,
                'file_url': '' if m.deleted_for_everyone else (m.file.url if m.file else ''),
                'file_type': '' if m.deleted_for_everyone else (m.file_type or ''),
                'file_name': '' if m.deleted_for_everyone else (m.content if m.file else ''),
                'timestamp': timezone.localtime(m.timestamp).strftime('%I:%M %p'),
                'message_id': m.id,
                'delivered': m.delivered,
                'is_read': m.is_read,
                'deleted': m.deleted_for_everyone,
                'is_mine': m.user.id == self.user.id,
            }
            for m in msgs
        ]


class NotificationConsumer(AsyncWebsocketConsumer):
    async def connect(self):
        self.user = self.scope['user']
        if not self.user.is_authenticated:
            await self.close(code=4001)
            return
        self.group_name = f'user_{self.user.id}'
        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()
        counts = await self.get_unread_counts()
        await self.send(text_data=json.dumps({
            'type': 'initial_counts', 'counts': counts,
        }))

    async def disconnect(self, close_code):
        if hasattr(self, 'group_name'):
            await self.channel_layer.group_discard(self.group_name, self.channel_name)

    async def unread_update(self, event):
        await self.send(text_data=json.dumps({
            'type': 'unread_update',
            'room': event['room'], 'count': event['count'],
        }))

    @database_sync_to_async
    def get_unread_counts(self):
        counts = {}
        for r in Room.objects.all():
            c = r.messages.filter(is_read=False).exclude(user=self.user).count()
            if c > 0:
                counts[r.name] = c
        return counts