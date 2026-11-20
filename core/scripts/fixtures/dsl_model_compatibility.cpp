// Acceptance-only observer. The generated runtime still creates and animates each model.
#include "../RjRuntime.h"
#include "Animation/AnimSingleNodeInstance.h"
#include "Animation/MorphTarget.h"
#include "Camera/CameraActor.h"
#include "Camera/CameraComponent.h"
#include "Components/PrimitiveComponent.h"
#include "Components/SkeletalMeshComponent.h"
#include "Engine/SkeletalMesh.h"
#include "HAL/FileManager.h"
#include "Misc/CommandLine.h"
#include "Misc/FileHelper.h"
#include "Misc/Parse.h"
#include "Misc/Paths.h"
#include "Serialization/JsonReader.h"
#include "Serialization/JsonSerializer.h"
#include "UnrealClient.h"

static void SaveCorpus(const FString& Directory, const TArray<TSharedPtr<FJsonValue>>& Rows, bool Complete) {
  auto Root = MakeShared<FJsonObject>();
  Root->SetBoolField(TEXT("complete"), Complete);
  Root->SetArrayField(TEXT("cases"), Rows);
  FString Text;
  FJsonSerializer::Serialize(Root, TJsonWriterFactory<>::Create(&Text));
  FFileHelper::SaveStringToFile(Text, *(Directory / TEXT("model-compat-runtime.json")), FFileHelper::EEncodingOptions::ForceUTF8WithoutBOM);
}

RJValue n_verifyModelCorpus(ARjRuntime* R, const TArray<RJValue>& Args) {
  if (!FParse::Param(FCommandLine::Get(), TEXT("rj-model-corpus"))) return RJBool(true);
  const FString Directory = FPaths::ProjectSavedDir() / TEXT("RuoJing");
  static bool Initialized = false;
  static TArray<TSharedPtr<FJsonValue>> Plan, Rows, Animations;
  static int32 Index = 0, ClipIndex = -1, Stage = 0;
  static RJEntity* Current = nullptr;
  static double Since = 0;
  static double AnimationTime = 0;
  static TArray<FTransform> Pose;
  static TArray<float> MorphWeights;
  static TSharedPtr<FJsonObject> Row;
  if (!Initialized) {
    FString Text;
    if (!FFileHelper::LoadFileToString(Text, *(Directory / TEXT("model-compat-plan.json")))
        || !FJsonSerializer::Deserialize(TJsonReaderFactory<>::Create(Text), Plan)) {
      UE_LOG(LogTemp, Error, TEXT("[rj] invalid corpus plan"));
      FPlatformMisc::RequestExitWithStatus(false, 2);
      return RJBool(true);
    }
    Initialized = true;
  }
  if (Index >= Plan.Num()) {
    SaveCorpus(Directory, Rows, true);
    UE_LOG(LogTemp, Display, TEXT("[rj] corpus complete: %d cases"), Rows.Num());
    FPlatformMisc::RequestExit(false);
    return RJBool(true);
  }
  const auto Spec = Plan[Index]->AsObject();
  const FString Id = Spec->GetStringField(TEXT("id"));
  const auto Clips = Spec->GetArrayField(TEXT("clips"));
  if (!Current) {
    UE_LOG(LogTemp, Display, TEXT("[rj] corpus begin: %s"), *Id);
    Row = MakeShared<FJsonObject>();
    Row->SetStringField(TEXT("id"), Id);
    Row->SetBoolField(TEXT("ok"), false);
    Animations.Reset();
    Current = R->SpawnEnt(Id, nullptr, nullptr, nullptr);
    Since = R->G.Time; Stage = 0; ClipIndex = -1;
    if (!Current || !Current->Obj) {
      Row->SetStringField(TEXT("error"), TEXT("Generated entity failed to spawn"));
      Rows.Add(MakeShared<FJsonValueObject>(Row));
      SaveCorpus(Directory, Rows, false);
      Current = nullptr; ++Index;
      return RJBool(false);
    }
  }
  TArray<UPrimitiveComponent*> Parts;
  Current->Obj->GetComponents<UPrimitiveComponent>(Parts);
  FBox Bounds(ForceInit);
  int32 Slots = 0, MissingMaterials = 0;
  for (auto* Part : Parts) {
    Part->UpdateBounds();
    Bounds += Part->Bounds.GetBox();
    for (int32 i = 0; i < Part->GetNumMaterials(); ++i) {
      ++Slots;
      if (!Part->GetMaterial(i)) ++MissingMaterials;
    }
  }
  auto* Model = Current->ModelMesh.Get();
  if (Model) Model->VisibilityBasedAnimTickOption = EVisibilityBasedAnimTickOption::AlwaysTickPoseAndRefreshBones;
  if (Bounds.IsValid && R->Cam) {
    const FVector Center = Bounds.GetCenter();
    const double Radius = FMath::Max(1.0, Bounds.GetExtent().Size());
    const FVector Eye = Center + FVector(1, 1.6, 0.75).GetSafeNormal() * Radius * 3.1;
    auto Assign = [](double* Dest, const FVector& Point) { Dest[0] = Point.X / 100; Dest[1] = Point.Z / 100; Dest[2] = -Point.Y / 100; };
    Assign(R->CAM.At, Eye); Assign(R->CAM.Look, Center);
    R->CAM.Fov = 45;
    auto& Post = R->Cam->GetCameraComponent()->PostProcessSettings;
    Post.bOverride_AutoExposureMethod = true;
    Post.AutoExposureMethod = EAutoExposureMethod::AEM_Manual;
    Post.bOverride_AutoExposureApplyPhysicalCameraExposure = true;
    Post.AutoExposureApplyPhysicalCameraExposure = false;
    Post.bOverride_AutoExposureBias = true; Post.AutoExposureBias = 0;
    Post.bOverride_BloomIntensity = true; Post.BloomIntensity = 0;
  }
  if (Stage == 0 && R->G.Time - Since >= 0.8) {
    Row->SetNumberField(TEXT("components"), Parts.Num());
    Row->SetNumberField(TEXT("material_slots"), Slots);
    Row->SetNumberField(TEXT("missing_materials"), MissingMaterials);
    Row->SetNumberField(TEXT("bones"), Model ? Model->GetNumBones() : 0);
    Row->SetNumberField(TEXT("morph_targets"), Model ? Model->GetSkeletalMeshAsset()->GetMorphTargets().Num() : 0);
    Row->SetNumberField(TEXT("bounds_radius_cm"), Bounds.IsValid ? Bounds.GetExtent().Size() : 0);
    Row->SetBoolField(TEXT("ok"), Parts.Num() > 0 && Bounds.IsValid && Bounds.GetExtent().Size() > 0 && MissingMaterials == 0);
    Stage = 1;
  }
  if (Stage == 1) {
    ++ClipIndex;
    if (ClipIndex < Clips.Num() && Model) {
      R->ModelPlay(RJEnt(Current), RJStr(Clips[ClipIndex]->AsString()), RJBool(true), RJNum(0.73));
      auto* Instance = Cast<UAnimSingleNodeInstance>(Model->GetAnimInstance());
      AnimationTime = Instance ? Instance->GetCurrentTime() : -1;
      Pose = Model->GetComponentSpaceTransforms();
      MorphWeights.Reset();
      for (const auto& Morph : Model->GetSkeletalMeshAsset()->GetMorphTargets()) MorphWeights.Add(Model->GetMorphTarget(Morph->GetFName()));
      Since = R->G.Time; Stage = 2;
    } else {
      const FString Filename = TEXT("model-compat-") + Id + TEXT(".png");
      IFileManager::Get().Delete(*(Directory / Filename));
      FScreenshotRequest::RequestScreenshot(Directory / Filename, false, false);
      Row->SetStringField(TEXT("screenshot"), Filename);
      Row->SetArrayField(TEXT("animations"), Animations);
      Since = R->G.Time; Stage = 3;
    }
  } else if (Stage == 2 && R->G.Time - Since >= 0.37) {
    auto Clip = MakeShared<FJsonObject>();
    auto* Instance = Cast<UAnimSingleNodeInstance>(Model->GetAnimInstance());
    const bool Clock = Instance && FMath::Abs(Instance->GetCurrentTime() - AnimationTime) > 0.0001;
    bool Changed = false;
    const auto& Now = Model->GetComponentSpaceTransforms();
    for (int32 i = 0; i < FMath::Min(Now.Num(), Pose.Num()); ++i) Changed |= !Now[i].Equals(Pose[i], 0.001);
    const auto& Morphs = Model->GetSkeletalMeshAsset()->GetMorphTargets();
    for (int32 i = 0; i < FMath::Min(Morphs.Num(), MorphWeights.Num()); ++i) Changed |= FMath::Abs(Model->GetMorphTarget(Morphs[i]->GetFName()) - MorphWeights[i]) > 0.0001;
    Clip->SetStringField(TEXT("name"), Clips[ClipIndex]->AsString());
    Clip->SetBoolField(TEXT("time_advanced"), Clock);
    Clip->SetBoolField(TEXT("pose_or_morph_changed"), Changed);
    Animations.Add(MakeShared<FJsonValueObject>(Clip));
    if (!Clock) Row->SetBoolField(TEXT("ok"), false);
    Stage = 1;
  } else if (Stage == 3 && R->G.Time - Since >= 0.25) {
    const bool Screenshot = IFileManager::Get().FileSize(*(Directory / Row->GetStringField(TEXT("screenshot")))) > 0;
    Row->SetBoolField(TEXT("screenshot_created"), Screenshot);
    if (!Screenshot || (!Model && Clips.Num())) Row->SetBoolField(TEXT("ok"), false);
    Rows.Add(MakeShared<FJsonValueObject>(Row));
    SaveCorpus(Directory, Rows, false);
    UE_LOG(LogTemp, Display, TEXT("[rj] corpus case: %s ok=%d clips=%d"), *Id, Row->GetBoolField(TEXT("ok")), Animations.Num());
    R->ActDestroy(RJEnt(Current));
    Current = nullptr; ++Index;
  }
  return RJBool(false);
}
