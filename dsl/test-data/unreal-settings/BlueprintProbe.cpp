#if WITH_EDITOR && WITH_DEV_AUTOMATION_TESTS
#include "RjGameplaySettings.h"
#include "EdGraph/EdGraph.h"
#include "EdGraphSchema_K2.h"
#include "Engine/Blueprint.h"
#include "Engine/BlueprintGeneratedClass.h"
#include "GameFramework/Actor.h"
#include "K2Node_FunctionEntry.h"
#include "K2Node_FunctionResult.h"
#include "K2Node_GetClassDefaults.h"
#include "Kismet2/BlueprintEditorUtils.h"
#include "Kismet2/KismetEditorUtilities.h"
#include "Misc/AutomationTest.h"
#include "UObject/StructOnScope.h"
#include "UObject/UnrealType.h"

IMPLEMENT_SIMPLE_AUTOMATION_TEST(FRjGameplayDefaultsTest, "RuoJing.GameplayDefaults.Blueprint",
    EAutomationTestFlags::EditorContext | EAutomationTestFlags::EngineFilter)

bool FRjGameplayDefaultsTest::RunTest(const FString&) {
    UClass* Settings = URjGameplaySettings::StaticClass();
    const auto* Speed = FindFProperty<FDoubleProperty>(Settings, TEXT("Rj_Player_speed"));
    if (!TestNotNull(TEXT("Reflected speed"), Speed)) return false;
    TestTrue(TEXT("Editable config, read-only in Blueprint"), Speed->HasAllPropertyFlags(CPF_Config | CPF_Edit | CPF_BlueprintVisible | CPF_BlueprintReadOnly));
    TestEqual(TEXT("Project settings category"), GetDefault<URjGameplaySettings>()->GetCategoryName(), FName(TEXT("Game")));

    const FName Name = MakeUniqueObjectName(GetTransientPackage(), UBlueprint::StaticClass(), TEXT("BP_RjSettingsProbe"));
    UBlueprint* Blueprint = FKismetEditorUtilities::CreateBlueprint(AActor::StaticClass(), GetTransientPackage(), Name,
        BPTYPE_Normal, UBlueprint::StaticClass(), UBlueprintGeneratedClass::StaticClass());
    if (!TestNotNull(TEXT("Transient blueprint"), Blueprint)) return false;
    UEdGraph* Graph = FBlueprintEditorUtils::CreateNewGraph(Blueprint, TEXT("ReadSpeed"), UEdGraph::StaticClass(), UEdGraphSchema_K2::StaticClass());
    FBlueprintEditorUtils::AddFunctionGraph(Blueprint, Graph, true, static_cast<UFunction*>(nullptr));
    TArray<UK2Node_FunctionEntry*> Entries;
    Graph->GetNodesOfClass(Entries);
    if (!TestEqual(TEXT("Function entry"), Entries.Num(), 1)) return false;
    auto* Result = FBlueprintEditorUtils::FindOrCreateFunctionResultNode(Entries[0]);
    FGraphNodeCreator<UK2Node_GetClassDefaults> Creator(*Graph);
    auto* Defaults = Creator.CreateNode();
    Creator.Finalize();
    const auto* Schema = GetDefault<UEdGraphSchema_K2>();
    Schema->TrySetDefaultObject(*Defaults->FindClassPin(), Settings);
    auto* Pin = Defaults->FindPin(TEXT("Rj_Player_speed"), EGPD_Output);
    if (!TestNotNull(TEXT("Get Class Defaults speed pin"), Pin)) return false;
    auto* Output = Result->CreateUserDefinedPin(TEXT("Speed"), Pin->PinType, EGPD_Input);
    if (!TestTrue(TEXT("Connect speed to function output"), Schema->TryCreateConnection(Pin, Output))) return false;
    FKismetEditorUtilities::CompileBlueprint(Blueprint);
    if (!TestTrue(TEXT("Blueprint compiled"), Blueprint->Status == BS_UpToDate)) return false;
    UObject* Instance = Blueprint->GeneratedClass->GetDefaultObject();
    UFunction* ReadSpeed = Instance->FindFunction(TEXT("ReadSpeed"));
    if (!TestNotNull(TEXT("Callable blueprint function"), ReadSpeed)) return false;
    const auto* OutputProperty = FindFProperty<FDoubleProperty>(ReadSpeed, TEXT("Speed"));
    if (!TestNotNull(TEXT("Function output"), OutputProperty)) return false;
    FStructOnScope Params(ReadSpeed);
    Instance->ProcessEvent(ReadSpeed, Params.GetStructMemory());
    return TestEqual(TEXT("Blueprint reads the config override"), OutputProperty->GetPropertyValue_InContainer(Params.GetStructMemory()), 13.5);
}
#endif
