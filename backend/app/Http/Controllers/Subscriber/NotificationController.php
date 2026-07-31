<?php

namespace App\Http\Controllers\Subscriber;

use App\Http\Controllers\Controller;
use App\Http\Resources\NotificationResource;
use App\Models\Notification;
use App\Models\Subscriber;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;

class NotificationController extends Controller
{
    public function index(Request $request): JsonResponse
    {
        /** @var Subscriber $subscriber */
        $subscriber = $request->user('subscriber');

        $notifications = $subscriber->notifications()->latest()->paginate(25);

        return NotificationResource::collection($notifications)->response();
    }

    public function read(Request $request, Notification $notification): JsonResponse
    {
        /** @var Subscriber $subscriber */
        $subscriber = $request->user('subscriber');

        if ($notification->subscriber_id !== $subscriber->id) {
            return response()->json(['message' => 'Not found.'], 404);
        }

        $notification->update(['read_at' => now()]);

        return (new NotificationResource($notification))->response();
    }
}
