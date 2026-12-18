import os
import time
from django.shortcuts import render, redirect
from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, FileResponse, Http404
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.core.files.storage import default_storage
from django.core.files.base import ContentFile
from django.conf import settings
from .models import Room, Message, UserProfile


def login_view(request):
    if request.user.is_authenticated:
        return redirect('/')
    if request.method == 'POST':
        u = request.POST.get('username')
        p = request.POST.get('password')
        user = authenticate(request, username=u, password=p)
        if user:
            login(request, user)
            messages.success(request, 'Logged in successfully ✅')
            return redirect('/')
        messages.error(request, 'Invalid username or password ❌')
        return render(request, 'chat/login.html')
    return render(request, 'chat/login.html')


def register_view(request):
    if request.method == 'POST':
        u = request.POST.get('username')
        p = request.POST.get('password')
        if not u or not p:
            messages.error(request, 'All fields are required ❌')
            return render(request, 'chat/register.html')
        if User.objects.filter(username=u).exists():
            messages.error(request, 'Username already taken ❌')
            return render(request, 'chat/register.html')
        user = User.objects.create_user(username=u, password=p)
        UserProfile.objects.get_or_create(user=user)
        messages.success(request, 'Registered successfully ✅ Please login.')
        return redirect('/login/')
    return render(request, 'chat/register.html')


def logout_view(request):
    logout(request)
    messages.success(request, 'Logged out successfully 👋')
    return redirect('/login/')


@login_required
def home(request):
    users = User.objects.exclude(id=request.user.id).order_by('username')

    user_list = []
    for u in users:
        try:
            room = Room.get_or_create_dm(request.user, u)
        except Exception as e:
            print(f"Room error: {e}")
            room = None

        unread = 0
        if room:
            unread = Message.objects.filter(
                room=room, is_read=False
            ).exclude(user=request.user).exclude(
                deleted_for=request.user
            ).count()

        profile, _ = UserProfile.objects.get_or_create(user=u)
        user_list.append({
            'username': u.username,
            'initial': u.username[0].upper(),
            'online': profile.is_online,
            'last_seen': profile.last_seen,
            'unread': unread,
            'room_name': room.name if room else '',
        })

    return render(request, 'chat/home.html', {'users': user_list})


@login_required
def chat_with(request, other_username):
    try:
        other_user = User.objects.get(username=other_username)
    except User.DoesNotExist:
        messages.error(request, 'User not found ❌')
        return redirect('/')

    if other_user.id == request.user.id:
        messages.error(request, 'Cannot chat with yourself ❌')
        return redirect('/')

    room = Room.get_or_create_dm(request.user, other_user)
    if not room:
        return redirect('/')

    return render(request, 'chat/room.html', {
        'room_name': room.name,
        'display_name': other_user.username,
        'other_username': other_user.username,
    })


@csrf_exempt
@login_required
def upload_file(request):
    if request.method == 'POST' and request.FILES.get('file'):
        f = request.FILES['file']
        safe_name = f'{int(time.time() * 1000)}_{f.name}'
        path = default_storage.save(f'chat_files/{safe_name}', ContentFile(f.read()))

        url = settings.MEDIA_URL + path
        url = url.replace('//', '/')

        ext = os.path.splitext(f.name)[1].lower()
        if ext in ['.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp', '.svg']:
            ftype = 'image'
        elif ext in ['.mp4', '.webm', '.mov', '.avi', '.mkv', '.3gp']:
            ftype = 'video'
        elif ext in ['.mp3', '.wav', '.ogg', '.m4a']:
            ftype = 'audio'
        else:
            ftype = 'file'

        print(f"✅ Uploaded: {path} → {url}")
        return JsonResponse({'url': url, 'type': ftype, 'name': f.name})

    return JsonResponse({'error': 'No file'}, status=400)


@login_required
def download_file(request, message_id):
    try:
        msg = Message.objects.get(id=message_id)
    except Message.DoesNotExist:
        raise Http404("Message not found")

    if not msg.file:
        raise Http404("No file attached")

    try:
        return FileResponse(
            msg.file.open('rb'),
            as_attachment=True,
            filename=msg.content or msg.file.name.split('/')[-1]
        )
    except FileNotFoundError:
        raise Http404("File not found on server")


@login_required
@require_POST
def delete_for_me(request, message_id):
    try:
        msg = Message.objects.get(id=message_id)
        msg.deleted_for.add(request.user)
        return JsonResponse({'success': True})
    except Message.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Not found'}, status=404)


@login_required
@require_POST
def delete_for_everyone(request, message_id):
    try:
        msg = Message.objects.get(id=message_id)
        if msg.user.id != request.user.id:
            return JsonResponse({'success': False, 'error': 'Not allowed'}, status=403)
        msg.deleted_for_everyone = True
        msg.content = '🚫 This message was deleted'
        msg.file = None
        msg.file_type = ''
        msg.save()
        return JsonResponse({'success': True})
    except Message.DoesNotExist:
        return JsonResponse({'success': False, 'error': 'Not found'}, status=404)