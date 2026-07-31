<?php

namespace App\Http\Controllers\Subscriber;

use App\Http\Controllers\Controller;
use App\Http\Requests\Subscriber\UpdateSubscriberSettingsRequest;
use App\Http\Resources\SubscriberSettingResource;
use App\Models\Subscriber;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;

class SubscriberSettingController extends Controller
{
    public function show(Request $request): JsonResponse
    {
        /** @var Subscriber $subscriber */
        $subscriber = $request->user('subscriber');

        return (new SubscriberSettingResource($subscriber->settings))->response();
    }

    public function update(UpdateSubscriberSettingsRequest $request): JsonResponse
    {
        /** @var Subscriber $subscriber */
        $subscriber = $request->user('subscriber');

        $subscriber->settings()->update($request->validated());

        return (new SubscriberSettingResource($subscriber->settings()->first()))->response();
    }
}
