<?php

namespace App\Http\Controllers\Admin;

use App\Http\Controllers\Controller;
use App\Http\Requests\Admin\StoreAnnouncementRequest;
use App\Http\Resources\AnnouncementResource;
use App\Models\AdminUser;
use App\Models\Announcement;
use App\Services\NotificationBroadcastService;
use Illuminate\Http\JsonResponse;

class AnnouncementController extends Controller
{
    public function index(): JsonResponse
    {
        return AnnouncementResource::collection(Announcement::query()->latest()->paginate(25))->response();
    }

    public function store(StoreAnnouncementRequest $request, NotificationBroadcastService $broadcast): JsonResponse
    {
        /** @var AdminUser $admin */
        $admin = $request->user('admin');

        $announcement = $admin->announcements()->create($request->validated());

        $broadcast->send($announcement);

        return (new AnnouncementResource($announcement->fresh()))->response()->setStatusCode(201);
    }
}
