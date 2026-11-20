// Acceptance-only native extension: observe the actual running components and render a texture.
#include "../RjRuntime.h"
#include "Animation/AnimSingleNodeInstance.h"
#include "Camera/CameraActor.h"
#include "Camera/CameraComponent.h"
#include "Components/SkeletalMeshComponent.h"
#include "Components/StaticMeshComponent.h"
#include "HAL/FileManager.h"
#include "Materials/MaterialInstanceDynamic.h"
#include "Misc/CommandLine.h"
#include "Misc/FileHelper.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "UnrealClient.h"

RJValue n_verifyAssets(ARjRuntime* R, const TArray<RJValue>& Args) {
  if (!FParse::Param(FCommandLine::Get(), TEXT("rj-asset-proof"))) return RJBool(true);
  if (R->Cam) {
    auto& Post = R->Cam->GetCameraComponent()->PostProcessSettings;
    Post.bOverride_AutoExposureMethod = true;
    Post.AutoExposureMethod = EAutoExposureMethod::AEM_Manual;
    Post.bOverride_AutoExposureApplyPhysicalCameraExposure = true;
    Post.AutoExposureApplyPhysicalCameraExposure = false;
    Post.bOverride_AutoExposureBias = true;
    Post.AutoExposureBias = 0;
    Post.bOverride_BloomIntensity = true;
    Post.BloomIntensity = 0;
  }
  static double FirstTime = -1, FirstAnimationTime = -1;
  static FVector FirstBone;
  USkeletalMeshComponent* Model = nullptr;
  UMaterialInstanceDynamic* Material = nullptr;
  for (const auto& Owned : R->G.Ents) {
    RJEntity* E = Owned.Get();
    if (E->ModelMesh.IsValid()) Model = E->ModelMesh.Get();
    if (!E->Obj) continue;
    TArray<UStaticMeshComponent*> Parts;
    E->Obj->GetComponents<UStaticMeshComponent>(Parts);
    for (auto* Part : Parts) {
      auto* Candidate = Cast<UMaterialInstanceDynamic>(Part->GetMaterial(0));
      if (Candidate && Candidate->K2_GetTextureParameterValue(TEXT("Texture"))) Material = Candidate;
    }
  }
  if (!Model || !Material) return RJBool(false);
  Model->VisibilityBasedAnimTickOption = EVisibilityBasedAnimTickOption::AlwaysTickPoseAndRefreshBones;
  auto* Animation = Cast<UAnimSingleNodeInstance>(Model->GetAnimInstance());
  if (!Animation || !Model->IsPlaying() || Model->GetBoneIndex(TEXT("hips")) < 0 || R->G.Time < 0.2) return RJBool(false);
  const FVector Bone = Model->GetBoneLocation(TEXT("hips"), EBoneSpaces::ComponentSpace);
  if (FirstTime < 0) {
    Material->EnsureIsComplete();
    FirstTime = R->G.Time;
    FirstAnimationTime = Animation->GetCurrentTime();
    FirstBone = Bone;
    return RJBool(false);
  }
  if (R->G.Time - FirstTime < 0.25) return RJBool(false);
  const bool Moved = FVector::Dist(FirstBone, Bone) > 0.1;
  const bool TimeAdvanced = FMath::Abs(Animation->GetCurrentTime() - FirstAnimationTime) > 0.01;
  const FLinearColor Tint = Material->K2_GetVectorParameterValue(TEXT("Color"));
  const bool Parameters = FMath::IsNearlyEqual(Tint.R, 1.0f) && FMath::IsNearlyEqual(Tint.G, 1.0f) && FMath::IsNearlyEqual(Tint.B, 1.0f)
    && FMath::IsNearlyEqual(Material->K2_GetScalarParameterValue(TEXT("Metallic")), 0.25f)
    && FMath::IsNearlyEqual(Material->K2_GetScalarParameterValue(TEXT("Roughness")), 0.65f)
    && FMath::IsNearlyEqual(Material->K2_GetScalarParameterValue(TEXT("Opacity")), 0.75f);
  const FString Directory = FPaths::ProjectSavedDir() / TEXT("RuoJing");
  IFileManager::Get().MakeDirectory(*Directory, true);
  FScreenshotRequest::RequestScreenshot(Directory / TEXT("texture-proof.png"), false, false);
  const FString Report = FString::Printf(TEXT("{\"material_parent\":\"%s\",\"texture_bound\":true,\"parameters_match\":%s,\"animation_time_advanced\":%s,\"bone_pose_changed\":%s,\"bone_delta_cm\":%.6f}"),
    *GetPathNameSafe(Material->Parent), Parameters ? TEXT("true") : TEXT("false"), TimeAdvanced ? TEXT("true") : TEXT("false"), Moved ? TEXT("true") : TEXT("false"), FVector::Dist(FirstBone, Bone));
  FFileHelper::SaveStringToFile(Report, *(Directory / TEXT("runtime-assets.json")), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
  UE_LOG(LogTemp, Display, TEXT("[rj] asset proof: %s"), *Report);
  return RJBool(true);
}
